#!/usr/bin/env python3
"""Launch a training script after stripping anaconda site-packages from sys.path.

The chat-llm venv was created with --system-site-packages. Anaconda's torchvision/scipy
break peft/transformers imports against the venv's torch/numpy. Keep anaconda stdlib
+ lib-dynload, drop only site-packages.
"""
from __future__ import annotations

import runpy
import sys


def _strip() -> None:
    cleaned = []
    for p in sys.path:
        norm = (p or "").replace("\\", "/")
        if "anaconda3/lib/python3.12/site-packages" in norm:
            continue
        if "anaconda3/lib/python3.11/site-packages" in norm:
            continue
        cleaned.append(p)
    sys.path[:] = cleaned


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: run_isolated.py <script.py> [args...]  OR  run_isolated.py -m <module> [args...]")
    _strip()
    if sys.argv[1] == "-m":
        if len(sys.argv) < 3:
            raise SystemExit("usage: run_isolated.py -m <module> [args...]")
        mod = sys.argv[2]
        sys.argv = sys.argv[2:]
        runpy.run_module(mod, run_name="__main__", alter_sys=True)
        return
    script = sys.argv[1]
    sys.argv = sys.argv[1:]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
