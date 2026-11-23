#!/usr/bin/env python3
"""Print IQ3_XXS GGUF metadata on the 4090 Strata data dir.

ISTA custom quant types may not be in older `gguf` enums; we still dump
metadata fields and best-effort tensor stats.
"""
from __future__ import annotations

import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path


def dump_with_gguf(path: Path) -> None:
    from gguf import GGUFReader

    r = GGUFReader(str(path))
    keys_want = (
        "general.",
        "llama.",
        "qwen",
        "expert",
        "block",
        "quant",
        "architecture",
        "name",
        "file_type",
    )
    for k in sorted(r.fields.keys()):
        if not any(s in k.lower() for s in keys_want):
            continue
        try:
            v = r.fields[k].parts[-1]
            if hasattr(v, "tolist"):
                v = v.tolist()
            print(f"  {k}: {v}")
        except Exception as exc:  # noqa: BLE001
            print(f"  {k}: <err {exc}>")
    try:
        c = Counter(str(t.tensor_type) for t in r.tensors)
        print("  tensor_types:", dict(c))
        print("  n_tensors:", len(r.tensors))
    except Exception as exc:  # noqa: BLE001
        print(f"  tensor enum failed ({exc}); use raw fallback below")


def dump_raw_header(path: Path, max_tensors: int = 30) -> None:
    """Minimal GGUF v3 reader for metadata + tensor type ids (no decode)."""
    # Spec: magic, version, n_tensors, n_kv, then kv pairs, then tensor infos
    with path.open("rb") as f:
        magic = f.read(4)
        if magic != b"GGUF":
            print(f"  not GGUF: {magic!r}")
            return
        version = struct.unpack("<I", f.read(4))[0]
        n_tensors, n_kv = struct.unpack("<QQ", f.read(16))
        print(f"  raw: version={version} n_tensors={n_tensors} n_kv={n_kv}")

        def read_str():
            (n,) = struct.unpack("<Q", f.read(8))
            return f.read(n).decode("utf-8", "replace")

        def skip_value(vtype: int):
            # GGUF value types: 0 UINT8 .. 12 STRING array etc. Keep common ones.
            if vtype == 0:  # UINT8
                f.read(1)
            elif vtype == 1:  # INT8
                f.read(1)
            elif vtype == 2:  # UINT16
                f.read(2)
            elif vtype == 3:  # INT16
                f.read(2)
            elif vtype == 4:  # UINT32
                f.read(4)
            elif vtype == 5:  # INT32
                f.read(4)
            elif vtype == 6:  # FLOAT32
                f.read(4)
            elif vtype == 7:  # BOOL
                f.read(1)
            elif vtype == 8:  # STRING
                read_str()
            elif vtype == 9:  # ARRAY
                (atype,) = struct.unpack("<I", f.read(4))
                (n,) = struct.unpack("<Q", f.read(8))
                for _ in range(n):
                    skip_value(atype)
            elif vtype == 10:  # UINT64
                f.read(8)
            elif vtype == 11:  # INT64
                f.read(8)
            elif vtype == 12:  # FLOAT64
                f.read(8)
            else:
                raise RuntimeError(f"unknown kv type {vtype}")

        interesting = []
        for _ in range(n_kv):
            key = read_str()
            (vtype,) = struct.unpack("<I", f.read(4))
            pos = f.tell()
            try:
                if vtype == 8:
                    val = read_str()
                    interesting.append((key, val))
                elif vtype == 4:
                    (val,) = struct.unpack("<I", f.read(4))
                    interesting.append((key, val))
                elif vtype == 5:
                    (val,) = struct.unpack("<i", f.read(4))
                    interesting.append((key, val))
                elif vtype == 10:
                    (val,) = struct.unpack("<Q", f.read(8))
                    interesting.append((key, val))
                elif vtype == 11:
                    (val,) = struct.unpack("<q", f.read(8))
                    interesting.append((key, val))
                elif vtype == 6:
                    (val,) = struct.unpack("<f", f.read(4))
                    interesting.append((key, val))
                else:
                    f.seek(pos)
                    skip_value(vtype)
                    continue
            except Exception:
                f.seek(pos)
                skip_value(vtype)
                continue

        for k, v in interesting:
            kl = k.lower()
            if any(
                s in kl
                for s in (
                    "general.",
                    "name",
                    "arch",
                    "file_type",
                    "quant",
                    "expert",
                    "block_count",
                    "embedding",
                    "context",
                )
            ):
                print(f"  {k}: {v}")

        # tensor infos: name, n_dims, dims[n], type, offset
        types = Counter()
        for i in range(n_tensors):
            name = read_str()
            (n_dims,) = struct.unpack("<I", f.read(4))
            dims = struct.unpack("<" + "Q" * n_dims, f.read(8 * n_dims))
            (ttype,) = struct.unpack("<I", f.read(4))
            (toff,) = struct.unpack("<Q", f.read(8))
            types[ttype] += 1
            if i < max_tensors:
                print(f"  tensor[{i}] type={ttype} dims={dims} name={name[:80]}")
        print(f"  type_id_counts: {dict(sorted(types.items()))}")
        print("  note: type id 42+ are ISTA/GSQ custom quants not in stock gguf enum")


def main() -> None:
    try:
        from gguf import GGUFReader  # noqa: F401
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gguf"])

    root = Path.home() / ".local/share/strata/Strata-data/models/IQ3_XXS"
    if not root.is_dir():
        raise SystemExit(f"missing {root}")

    print(f"dir: {root}")
    print(f"total: {sum(p.stat().st_size for p in root.glob('*.gguf'))/1e9:.2f} GB\n")

    for p in sorted(root.glob("*.gguf")):
        print(f"== {p.name} ({p.stat().st_size/1e9:.2f} GB) ==")
        try:
            dump_with_gguf(p)
        except Exception as exc:  # noqa: BLE001
            print(f"  gguf lib failed: {exc}")
            dump_raw_header(p)
        print()


if __name__ == "__main__":
    main()
