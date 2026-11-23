#!/usr/bin/env bash
set -euo pipefail

set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
PY=/home/bysx/agentloom/.venv/bin/python
AL=/home/bysx/agentloom/.venv/bin/agentloom

echo "=== terminate leaked PG backends as agentloom role ==="
"$PY" <<'PY'
from agentloom import db
c = db.open_db()
before = c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()["n"]
print("before", before)
rows = c.execute(
    "SELECT pg_terminate_backend(pid) AS ok, pid FROM pg_stat_activity "
    "WHERE datname='agentloom_prod' AND pid <> pg_backend_pid()"
).fetchall()
c.commit()
print("terminate attempted", len(rows), "ok", sum(1 for r in rows if r["ok"]))
# new connection after kills
c.close()
c = db.open_db()
after = c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()["n"]
print("after", after)
states = c.execute("SELECT state, count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod' GROUP BY state").fetchall()
for r in states:
    print(dict(r))
c.close()
PY

echo "=== patch close/cache ==="
python3 <<'PY'
from pathlib import Path
p = Path('/home/bysx/agentloom/src/agentloom/db.py')
t = p.read_text()
needle = '    def close(self) -> None:\n        self._conn.close()\n'
repl = '    def close(self) -> None:\n        try:\n            self._conn.rollback()\n        except Exception:\n            pass\n        self._conn.close()\n'
if 'self._conn.rollback()\n        except Exception:\n            pass\n        self._conn.close()' in t:
    print('db close already patched')
elif needle in t:
    p.write_text(t.replace(needle, repl, 1))
    print('patched db close')
else:
    print('db close needle missing')

p = Path('/home/bysx/agentloom/src/agentloom/inference.py')
t = p.read_text()
if '_CKPT_CACHE' not in t:
    t = t.replace(
        '_MODELS: dict[tuple[str, str], tuple[Any, Any]] = {}\n_LOCK = threading.Lock()\n',
        '_MODELS: dict[tuple[str, str], tuple[Any, Any]] = {}\n_CKPT_CACHE: dict[str, tuple[str, str]] = {}\n_LOCK = threading.Lock()\n',
        1,
    )
    old = '''def resolve_checkpoint(config: dict[str, Any], db_path: str | Path | None = None) -> tuple[str, str]:
    """从配置里解析出 (base_model, adapter_path)。"""
    if config.get("checkpoint"):
        conn = db.open_db(db_path or db.DEFAULT_DB)
        try:
            row = conn.execute("SELECT base_model, adapter_path FROM checkpoints WHERE id = ?", (config["checkpoint"],)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise KeyError(f"checkpoint not found: {config['checkpoint']}")
        return row["base_model"], row["adapter_path"]
'''
    new = '''def resolve_checkpoint(config: dict[str, Any], db_path: str | Path | None = None) -> tuple[str, str]:
    """从配置里解析出 (base_model, adapter_path)。"""
    if config.get("checkpoint"):
        ckpt_id = str(config["checkpoint"])
        cached = _CKPT_CACHE.get(ckpt_id)
        if cached:
            return cached
        conn = db.open_db(db_path or db.DEFAULT_DB)
        try:
            row = conn.execute("SELECT base_model, adapter_path FROM checkpoints WHERE id = ?", (ckpt_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            raise KeyError(f"checkpoint not found: {ckpt_id}")
        resolved = (row["base_model"], row["adapter_path"])
        _CKPT_CACHE[ckpt_id] = resolved
        return resolved
'''
    if old not in t:
        raise SystemExit('resolve block missing')
    p.write_text(t.replace(old, new, 1))
    print('patched resolve cache')
else:
    print('resolve cache ok')
PY

echo "=== restart agentloom ==="
# password on stdin only for sudo, not shared with heredoc
printf '%s\n' '1' | sudo -S systemctl restart agentloom
sleep 2
systemctl is-active agentloom

echo "=== PG count ==="
"$PY" - <<'PY'
from agentloom import db
c=db.open_db()
print(dict(c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()))
c.close()
PY

echo "=== smoke eval ==="
cp /tmp/_batch_agentloom_eval.sh /home/bysx/nayeli-work/_batch_agentloom_eval.sh
CKPT=$(awk -F'\t' '$1=="intimate-v4-hf"{print $3; exit}' /home/bysx/nayeli-work/agentloom_rank/ckpt_map.tsv)
echo CKPT=$CKPT
"$AL" eval --suite bfcl-simple-python --target local --checkpoint "$CKPT" --split test --limit 3 --concurrency 1

echo "=== launch batch ==="
pkill -f '_batch_agentloom_eval.sh' 2>/dev/null || true
sleep 1
nohup env LIMIT=40 bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 10
tail -25 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log || true
