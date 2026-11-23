#!/usr/bin/env python3
from agentloom import db

conn = db.open_db()
run_id = "run_a30241e9e636"
print("=== case details ===")
for row in conn.execute(
    "SELECT sample_uid, passed, score, scores FROM run_cases WHERE run_id = ? ORDER BY sample_uid",
    (run_id,),
):
    scores = db.loads(row["scores"], [])
    print(f"\n[{row['sample_uid']}] passed={row['passed']} score={row['score']}")
    for s in scores:
        meta = s.get("meta") or {}
        flag = ""
        if meta.get("degraded"):
            flag = " [DEGRADED/兜底]"
        if meta.get("blocked"):
            flag = " [BLOCKED]"
        print(
            f"  - {s.get('name')}: {s.get('score')} passed={s.get('passed')}{flag}"
            f" | {(s.get('detail') or '')[:160]}"
        )
conn.close()
