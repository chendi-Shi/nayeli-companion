#!/usr/bin/env python3
"""把清洗后的 chat JSONL 打成 messages SFT 语料（system 必须在 messages 里）。

每行：
  {"messages":[system,user,assistant,...], "meta":{...}}

- system 进入 messages，不用旁路字段
- 可用 --rewrite-system 注入同义人设变体（避免死记一段 prompt）
- 床上：intimate + 15% daily 回放；日常：daily 原集

用法：
  python3 train/prep_sft_mix.py \\
    --intimate curated/train.jsonl \\
    --daily /home/bysx/chat-llm-gf/training/sft/en_train_v1d_sel.jsonl \\
    --outdir ./train/data \\
    --intimate-name intimate_v2 --daily-name daily_v2 \\
    --rewrite-system
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_TRAIN = Path(__file__).resolve().parent
if str(_TRAIN) not in sys.path:
    sys.path.insert(0, str(_TRAIN))
from system_variants import variants_for  # noqa: E402


def _ensure_system(msgs: list[dict[str, Any]], fallback: str) -> list[dict[str, Any]]:
    msgs = [dict(m) for m in msgs]
    if msgs and msgs[0].get("role") == "system":
        return msgs
    # promote legacy fields already handled; otherwise inject fallback
    return [{"role": "system", "content": fallback}] + msgs


def _rewrite_system(msgs: list[dict[str, Any]], variants: list[str], rng: random.Random) -> list[dict[str, Any]]:
    if not variants:
        return msgs
    msgs = [dict(m) for m in msgs]
    sys_msg = {"role": "system", "content": rng.choice(variants)}
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = sys_msg
    else:
        msgs = [sys_msg] + msgs
    return msgs


def load_chat_jsonl(
    path: Path,
    *,
    kind: str = "daily",
    rewrite_system: bool = False,
    rng: random.Random | None = None,
) -> list[dict[str, Any]]:
    rng = rng or random.Random(0)
    variants = variants_for(kind) if rewrite_system else []
    fallback = variants[0] if variants else "You are Nayeli, his girlfriend."
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            msgs = obj.get("messages")
            if not msgs and {"system", "user", "reply"} <= set(obj):
                msgs = [
                    {"role": "system", "content": obj["system"]},
                    {"role": "user", "content": obj["user"]},
                    {"role": "assistant", "content": obj["reply"]},
                ]
            if not isinstance(msgs, list) or len(msgs) < 2:
                continue
            if msgs[-1].get("role") != "assistant":
                continue
            msgs = _ensure_system(msgs, fallback)
            if rewrite_system:
                msgs = _rewrite_system(msgs, variants, rng)
            if not any(m.get("role") == "system" for m in msgs):
                continue
            meta = dict(obj.get("meta") or {})
            meta.setdefault("uid", meta.get("uid") or f"{path.stem}-{i}")
            meta.setdefault("src_file", path.name)
            meta.setdefault("kind", kind)
            rows.append({"messages": msgs, "meta": meta})
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def fingerprint(rows: list[dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for r in rows:
        uid = (r.get("meta") or {}).get("uid", "")
        asst = r["messages"][-1]["content"]
        user = next((m["content"] for m in r["messages"] if m["role"] == "user"), "")
        h.update(f"{uid}\0{user}\0{asst}\n".encode())
    return h.hexdigest()


def sample_n(rows: list[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    if n <= 0:
        return []
    if n >= len(rows):
        return list(rows)
    return rng.sample(rows, n)


def mix_intimate(
    intimate: list[dict[str, Any]],
    daily: list[dict[str, Any]],
    *,
    daily_ratio: float,
    rng: random.Random,
) -> list[dict[str, Any]]:
    """最终集合里 daily 约占 daily_ratio（默认 0.15）。"""
    if daily_ratio <= 0 or not daily:
        out = list(intimate)
    else:
        n_daily = int(round(len(intimate) * daily_ratio / (1.0 - daily_ratio)))
        keep_daily = sample_n(daily, n_daily, rng)
        tagged = [
            {
                "messages": r["messages"],
                "meta": {**(r.get("meta") or {}), "replay": "daily"},
            }
            for r in keep_daily
        ]
        out = list(intimate) + tagged
    rng.shuffle(out)
    return out


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    phases = Counter((r.get("meta") or {}).get("phase", "") for r in rows)
    scen = Counter((r.get("meta") or {}).get("scenario", "") for r in rows)
    replay = sum(1 for r in rows if (r.get("meta") or {}).get("replay") == "daily")
    return {
        "n": len(rows),
        "daily_replay": replay,
        "phases": dict(phases),
        "scenarios": dict(scen),
        "data_hash": fingerprint(rows),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--intimate", type=Path, help="清洗后的床上 chat jsonl（优先 curated/train.jsonl）")
    ap.add_argument("--daily", type=Path, required=True, help="日常 chat jsonl（如 en_train_v1d_sel.jsonl）")
    ap.add_argument("--outdir", type=Path, default=Path("./train/data"))
    ap.add_argument("--intimate-name", default="intimate_v2")
    ap.add_argument("--daily-name", default="daily_v2")
    ap.add_argument("--daily-ratio", type=float, default=0.15, help="床上混料里日常回放占比")
    ap.add_argument("--daily-max", type=int, default=0, help="日常训练集上限，0=全量")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--skip-intimate", action="store_true")
    ap.add_argument("--skip-daily", action="store_true")
    ap.add_argument(
        "--rewrite-system",
        action="store_true",
        help="用同义人设变体替换/注入 system，避免只死记一段 prompt",
    )
    a = ap.parse_args()
    rng = random.Random(a.seed)

    daily = load_chat_jsonl(a.daily, kind="daily", rewrite_system=a.rewrite_system, rng=rng)
    if not daily:
        raise SystemExit(f"daily 为空: {a.daily}")
    print(f"daily loaded {len(daily)} from {a.daily} rewrite_system={a.rewrite_system}")

    manifest: dict[str, Any] = {
        "seed": a.seed,
        "daily_src": str(a.daily),
        "rewrite_system": a.rewrite_system,
        "format": "messages_jsonl_system_required",
    }

    if not a.skip_intimate:
        if not a.intimate:
            raise SystemExit("需要 --intimate，或加 --skip-intimate")
        intimate = load_chat_jsonl(
            a.intimate, kind="intimate", rewrite_system=a.rewrite_system, rng=rng
        )
        if not intimate:
            raise SystemExit(f"intimate 为空: {a.intimate}")
        print(f"intimate loaded {len(intimate)} from {a.intimate}")
        mixed = mix_intimate(intimate, daily, daily_ratio=a.daily_ratio, rng=rng)
        out = a.outdir / f"{a.intimate_name}.jsonl"
        write_jsonl(out, mixed)
        info = summarize(mixed)
        info.update(
            {
                "path": str(out),
                "intimate_src": str(a.intimate),
                "daily_ratio": a.daily_ratio,
                "intimate_n": len(intimate),
            }
        )
        manifest["intimate"] = info
        print(
            f"wrote {out} n={info['n']} "
            f"(intimate={len(intimate)} + daily_replay={info['daily_replay']}) "
            f"hash={info['data_hash'][:16]}"
        )

    if not a.skip_daily:
        rows = list(daily)
        if a.daily_max and len(rows) > a.daily_max:
            rows = sample_n(rows, a.daily_max, rng)
        rng.shuffle(rows)
        out = a.outdir / f"{a.daily_name}.jsonl"
        write_jsonl(out, rows)
        info = summarize(rows)
        info["path"] = str(out)
        manifest["daily"] = info
        print(f"wrote {out} n={info['n']} hash={info['data_hash'][:16]}")

    man_path = a.outdir / "manifest.json"
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifest -> {man_path}")


if __name__ == "__main__":
    main()
