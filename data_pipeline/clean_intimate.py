#!/usr/bin/env python3
"""Clean the generated intimate corpus: dedupe, phase caps, language, banned patterns, optional judge."""
import argparse, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

PHASE_MAX = {"P0": 20, "P1": 22, "P2": 16, "P3": 14, "P4": 10, "P7": 24, "PX": 20}
PHASE_MIN = 2

AI = re.compile(r"\b(as an ai|language model|i am an ai|i'm an ai|assistant|chatbot)\b", re.I)
NARRATE = re.compile(r"\b(i (moan|gasp|arch|shiver|tremble|whimper|sigh)|my body|she (moans|gasps))\b", re.I)
FETCH = re.compile(r"\b(i'?ll|i will|i'?m going to|let me)\b[^.]{0,20}\b(get|make|bring|pour|open|cook|grab|fetch|fix)\b", re.I)
CJK = re.compile(r"[\u4e00-\u9fff]")
BADCHARS = re.compile(r"[*\[\]{}<>#|]")
WS = re.compile(r"\s+")


def norm(t: str) -> str:
    return WS.sub(" ", t.strip().lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default=str(Path.home() / "nayeli-work/intimate_clean.md"))
    ap.add_argument("--max-question", type=float, default=0.25)
    ap.add_argument("--opener-cap", type=float, default=0.03)
    ap.add_argument("--user-cap", type=int, default=2, help="max times the same user line may appear")
    a = ap.parse_args()

    rows = [json.loads(l) for l in Path(a.inp).expanduser().read_text(encoding="utf-8").splitlines() if l.strip()]
    total = len(rows)
    drops = Counter()
    keep, seen, users, openers = [], set(), Counter(), Counter()
    q_total = 0
    opener_cap = max(5, int(total * a.opener_cap))

    for r in rows:
        msgs = r.get("messages") or []
        user = next((m["content"] for m in msgs if m.get("role") == "user"), "").strip()
        reply = next((m["content"] for m in msgs if m.get("role") == "assistant"), "").strip()
        phase = (r.get("meta") or {}).get("phase", "P1")
        words = len(reply.split())

        if not user or not reply:
            drops["empty"] += 1; continue
        if CJK.search(user + reply) or BADCHARS.search(reply):
            drops["format"] += 1; continue
        if not 3 <= len(user.split()) <= 32:
            drops["user_len"] += 1; continue
        if not PHASE_MIN <= words <= PHASE_MAX.get(phase, 20):
            drops["reply_len"] += 1; continue
        if AI.search(reply) or NARRATE.search(reply) or FETCH.search(reply):
            drops["banned"] += 1; continue
        if len(set(reply.lower().split())) < max(2, words * 0.5):
            drops["repetitive"] += 1; continue

        is_q = reply.endswith("?")
        if is_q and q_total / max(1, len(keep)) >= a.max_question and len(keep) > 50:
            drops["question_rate"] += 1; continue
        if users[norm(user)] >= a.user_cap:
            drops["dup_user"] += 1; continue
        opener = " ".join(reply.lower().split()[:2])
        if openers[opener] >= opener_cap:
            drops["opener_cap"] += 1; continue
        key = (norm(user), norm(reply))
        if key in seen:
            drops["dup_pair"] += 1; continue

        seen.add(key); users[norm(user)] += 1; openers[opener] += 1
        q_total += int(is_q)
        keep.append(r)

    # balance: cap every phase to the smallest phase count
    per = defaultdict(list)
    for r in keep:
        per[(r.get("meta") or {}).get("phase", "P1")].append(r)
    if per:
        counts = sorted(len(v) for v in per.values())
        median = counts[len(counts) // 2]
        cap = max(int(median * 0.9), min(counts))
        balanced = [r for v in per.values() for r in v[:cap]]
        balanced.sort(key=lambda r: (r["meta"]["phase"], r["messages"][1]["content"]))
        keep = balanced

    Path(a.out).expanduser().write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep), encoding="utf-8")

    ph = Counter((r.get("meta") or {}).get("phase") for r in keep)
    w = [len(r["messages"][2]["content"].split()) for r in keep]
    q = sum(r["messages"][2]["content"].strip().endswith("?") for r in keep)
    lines = ["# 床上语料清洗报告", "",
             f"- 输入 {total} 条 → 保留 **{len(keep)}** 条（{100*len(keep)/max(1,total):.1f}%）",
             f"- 各 phase：{dict(ph)}",
             f"- 平均 {sum(w)/max(1,len(w)):.1f} 词，p95 {sorted(w)[int(len(w)*.95)] if w else 0} 词，问句 {100*q/max(1,len(keep)):.0f}%",
             "", "## 丢弃原因", "", "| 原因 | 条数 |", "|---|---:|"]
    for k, v in drops.most_common():
        lines.append(f"| {k} | {v} |")
    Path(a.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"kept {len(keep)}/{total} -> {a.out}; report {a.report}", flush=True)
    print("drops:", dict(drops), flush=True)


if __name__ == "__main__":
    main()
