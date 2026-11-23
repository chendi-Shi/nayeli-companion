#!/usr/bin/env python3
"""Mac-side database for the board's per-turn latency log.

The board appends one JSON record per line to logs/latency.jsonl
(types: seg / drop / turn). This script loads those lines into
data/latency.db (SQLite) so they can be queried over time.

Re-running is safe: every line is keyed by its SHA-1, so duplicates are
ignored and only new lines are inserted.

Commands:
  python3 latency_db.py pull                 # copy from board, then load
  python3 latency_db.py load [path.jsonl]    # load a local file (default data/latency_board.jsonl)
  python3 latency_db.py turns [-n 30] [--since "2026-11-20 14:00"]
  python3 latency_db.py summary [--since "..."] [--until "..."]
  python3 latency_db.py sql "select ..."     # ad-hoc query, prints rows

Tables / views:
  records  one row per log line (raw JSON kept in `raw`)
  turns    view over type='turn' with the timing fields extracted

`pull` uses the board copy helper at /tmp/scpboard_big.exp (not part of the
repo, it holds the board login). If it is missing, copy the file by hand.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
DB = os.path.join(DATA, "latency.db")
DEFAULT_JSONL = os.path.join(DATA, "latency_board.jsonl")
BOARD_LOG = "orangepi@192.168.1.38:/home/orangepi/chat/logs/latency.jsonl"
PULL_HELPER = "/tmp/scpboard_big.exp"

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id        INTEGER PRIMARY KEY,
    hash      TEXT NOT NULL UNIQUE,
    ts        TEXT,
    type      TEXT,
    outcome   TEXT,
    src       TEXT,
    stage     TEXT,
    text      TEXT,
    raw       TEXT NOT NULL,
    loaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_records_ts   ON records(ts);
CREATE INDEX IF NOT EXISTS idx_records_type ON records(type);

DROP VIEW IF EXISTS turns;
CREATE VIEW turns AS
SELECT
    id,
    ts,
    outcome,
    stage,
    src,
    spec,
    text,
    tier,
    phase,
    speech_s,
    utt_s,
    json_extract(raw, '$.t_ms.vad_end')          AS vad_end_ms,
    json_extract(raw, '$.t_ms.endpoint')         AS endpoint_ms,
    json_extract(raw, '$.t_ms.asr_done')         AS asr_done_ms,
    json_extract(raw, '$.t_ms.gen_start')        AS gen_start_ms,
    json_extract(raw, '$.t_ms.first_token')      AS first_token_ms,
    json_extract(raw, '$.t_ms.first_sentence')   AS first_sentence_ms,
    json_extract(raw, '$.t_ms.ack')              AS ack_ms,
    json_extract(raw, '$.t_ms.first_audio')      AS first_audio_ms,
    json_extract(raw, '$.e2e_ms.first_audio_from_energy_end') AS first_audio_from_stop_ms,
    json_extract(raw, '$.e2e_ms.ack_from_energy_end')         AS ack_from_stop_ms,
    -- prefill/decode numbers are only trusted for replies that ran the
    -- local LLM; older rows for 台词/cloud turns hold stale values.
    CASE WHEN src = '本地' THEN json_extract(raw, '$.llm_prefill_tok') END AS prefill_tok,
    CASE WHEN src = '本地' THEN json_extract(raw, '$.llm_prefill_ms')  END AS prefill_ms,
    CASE WHEN src = '本地' THEN json_extract(raw, '$.llm_decode_tok')  END AS decode_tok,
    CASE WHEN src = '本地' THEN json_extract(raw, '$.llm_decode_ms')   END AS decode_ms
FROM (
    SELECT id, ts, outcome, stage, src, text, raw,
           json_extract(raw, '$.spec')          AS spec,
           json_extract(raw, '$.tier')          AS tier,
           json_extract(raw, '$.phase')         AS phase,
           json_extract(raw, '$.speech_s')      AS speech_s,
           json_extract(raw, '$.utt_s')         AS utt_s
    FROM records WHERE type = 'turn'
);
"""


def connect():
    os.makedirs(DATA, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def load(path):
    """Insert every new line of a JSONL file. Returns (new, total)."""
    if not os.path.exists(path):
        sys.exit(f"no such file: {path}")
    con = connect()
    now = dt.datetime.now().isoformat(timespec="seconds")
    new = total = bad = 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                r = json.loads(line)
            except ValueError:
                bad += 1
                continue
            h = hashlib.sha1(line.encode("utf-8")).hexdigest()
            cur = con.execute(
                "INSERT OR IGNORE INTO records "
                "(hash, ts, type, outcome, src, stage, text, raw, loaded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (h, r.get("ts"), r.get("type"), r.get("outcome"),
                 r.get("src"), r.get("stage"), r.get("text"), line, now))
            new += cur.rowcount
    con.commit()
    con.close()
    print(f"loaded {path}: {new} new / {total} lines"
          + (f" ({bad} unparsable)" if bad else ""))
    return new, total


def pull():
    if not os.path.exists(PULL_HELPER):
        sys.exit(f"pull helper {PULL_HELPER} missing; copy {BOARD_LOG} "
                 f"to {DEFAULT_JSONL} by hand, then run `load`")
    os.makedirs(DATA, exist_ok=True)
    r = subprocess.run(["expect", PULL_HELPER, BOARD_LOG, DEFAULT_JSONL],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not os.path.exists(DEFAULT_JSONL):
        sys.exit(f"pull failed (rc={r.returncode}): {r.stdout[-300:]} {r.stderr[-300:]}")
    load(DEFAULT_JSONL)


def _since_clause(since, until):
    clauses, args = [], []
    if since:
        clauses.append("ts >= ?")
        args.append(since)
    if until:
        clauses.append("ts <= ?")
        args.append(until)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, args


def turns_cmd(n, since, until):
    con = connect()
    where, args = _since_clause(since, until)
    rows = con.execute(
        f"SELECT * FROM turns{where} ORDER BY ts DESC LIMIT ?", args + [n]).fetchall()
    print(f"{'ts':19} {'stg':4} {'src':4} {'tier':10} | {'stop>ack':>8} "
          f"{'stop>1st':>8} {'1st_tok':>7} {'prefill':>13} | text")
    for r in rows:
        pf = (f"{r['prefill_tok']}t/{r['prefill_ms']:.0f}ms"
              if r["prefill_tok"] is not None and r["prefill_ms"] is not None else "-")
        print(f"{r['ts'] or '':19} {r['stage'] or '':4} {r['src'] or '':4} "
              f"{(r['tier'] or ''):10} | {_fmt(r['ack_from_stop_ms']):>8} "
              f"{_fmt(r['first_audio_from_stop_ms']):>8} {_fmt(r['first_token_ms']):>7} "
              f"{pf:>13} | {(r['text'] or '')[:60]}")


def _fmt(v):
    return "-" if v is None else f"{v:.0f}"


def summary_cmd(since, until):
    con = connect()
    where, args = _since_clause(since, until)
    rows = con.execute(f"SELECT * FROM turns{where}", args).fetchall()
    print(f"turns: {len(rows)}  (ts {since or 'all'} .. {until or 'now'})")
    fields = [("stop -> ack", "ack_from_stop_ms"),
              ("stop -> first audio", "first_audio_from_stop_ms"),
              ("endpoint -> first audio", None),
              ("first token (from gen start)", None),
              ("prefill tokens", "prefill_tok"),
              ("prefill ms", "prefill_ms")]
    for label, key in fields:
        if key is None:
            continue
        vals = [r[key] for r in rows if r[key] is not None]
        if not vals:
            print(f"  {label:28} n=0")
            continue
        vals.sort()
        p90 = vals[min(len(vals) - 1, int(round(0.9 * (len(vals) - 1))))]
        print(f"  {label:28} n={len(vals):3d} median={statistics.median(vals):8.1f} "
              f"p90={p90:8.1f} max={vals[-1]:8.1f}")
    by_tier = {}
    for r in rows:
        if r["first_audio_from_stop_ms"] is None:
            continue
        by_tier.setdefault(r["tier"] or "?", []).append(r["first_audio_from_stop_ms"])
    for tier, vals in sorted(by_tier.items()):
        print(f"  first audio by tier {tier:10} n={len(vals):3d} "
              f"median={statistics.median(vals):.0f}")


def sql_cmd(query):
    con = connect()
    cur = con.execute(query)
    cols = [d[0] for d in cur.description] if cur.description else []
    if cols:
        print("\t".join(cols))
    for row in cur.fetchall():
        print("\t".join("" if v is None else str(v) for v in row))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pull")
    p_load = sub.add_parser("load")
    p_load.add_argument("path", nargs="?", default=DEFAULT_JSONL)
    p_turns = sub.add_parser("turns")
    p_turns.add_argument("-n", type=int, default=30)
    p_turns.add_argument("--since", default="")
    p_turns.add_argument("--until", default="")
    p_sum = sub.add_parser("summary")
    p_sum.add_argument("--since", default="")
    p_sum.add_argument("--until", default="")
    p_sql = sub.add_parser("sql")
    p_sql.add_argument("query")
    a = ap.parse_args()

    if a.cmd == "pull":
        pull()
    elif a.cmd == "load":
        load(a.path)
    elif a.cmd == "turns":
        turns_cmd(a.n, a.since, a.until)
    elif a.cmd == "summary":
        summary_cmd(a.since, a.until)
    elif a.cmd == "sql":
        sql_cmd(a.query)


if __name__ == "__main__":
    main()
