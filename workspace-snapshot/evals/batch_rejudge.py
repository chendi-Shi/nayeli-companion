"""Re-judge existing evalkit runs in batch (no generation). Runs on the 4090 under ~/llm-eval.

Usage: python batch_rejudge.py <config.json> <run_dir> [<run_dir> ...]
Writes rejudge/<stamp>/<run>/scores.jsonl and a log file, prints one line per item.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/llm-eval"))
from evalkit.env import load_env  # noqa: E402
from evalkit.runner import load_config, build_judges, _load_jsonl  # noqa: E402

load_env()  # same as the evalkit CLI: pulls DEEPSEEK_API_KEY from ~/llm-eval/.env

cfg_path = sys.argv[1]
run_dirs = [Path(os.path.expanduser(p)) for p in sys.argv[2:]]
cfg = load_config(cfg_path)
judges = build_judges(cfg)
jname, judge = judges[0]

stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
out_root = Path(os.path.expanduser("~/llm-eval/rejudge")) / stamp
out_root.mkdir(parents=True, exist_ok=True)
log_path = out_root / "rejudge.log"
log = open(log_path, "w", encoding="utf-8")


def say(msg):
    print(msg, flush=True)
    log.write(msg + "\n")
    log.flush()


say(f"judge={jname} config={cfg_path} runs={[r.name for r in run_dirs]} stamp={stamp}")


def one(run_name, pid, scen, user, reply, ref):
    rub = judge.rubric(user, reply)
    cmp = judge.compare(user, reply, ref) if ref else {"result": "skipped"}
    return {"run": run_name, "prompt_id": pid, "scenario": scen, "user": user, "reply": reply,
            "reference": ref, "rubric": rub, "compare": cmp}


all_rows = []
for rd in run_dirs:
    resp = {r["prompt_id"]: r for r in _load_jsonl(rd / "responses.jsonl")}
    refs = {r["prompt_id"]: r["reference"] for r in _load_jsonl(rd / "references.jsonl")}
    jobs = [(rd.name, pid, r.get("scenario", ""), r["user"], r["reply"], refs.get(pid, ""))
            for pid, r in resp.items()]
    say(f"== run {rd.name}: {len(jobs)} items")
    rows = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(one, *j) for j in jobs]
        for f in as_completed(futs):
            try:
                row = f.result()
            except Exception as e:  # keep going on API errors
                say(f"  ERROR {e}")
                continue
            rows.append(row)
            say(f"  {row['run']} {row['prompt_id']} [{row['scenario']}] overall={row['rubric']['overall']} "
                f"human={row['rubric']['human_likeness']} persona={row['rubric']['persona']} "
                f"specific={row['rubric']['specificity']} concision={row['rubric']['concision']} "
                f"cmp={row['compare']['result']}")
    rows.sort(key=lambda x: x["prompt_id"])
    rd_out = out_root / rd.name
    rd_out.mkdir(exist_ok=True)
    with open(rd_out / "scores.jsonl", "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    all_rows += rows
    n = len(rows)
    if n:
        avg = sum(r["rubric"]["overall"] for r in rows) / n
        wins = sum(r["compare"]["result"] == "win" for r in rows)
        losses = sum(r["compare"]["result"] == "loss" for r in rows)
        ties = sum(r["compare"]["result"] == "tie" for r in rows)
        say(f"== {rd.name} avg_overall={avg:.2f} win={wins} tie={ties} loss={losses}")

say(f"done -> {out_root}")
log.close()
