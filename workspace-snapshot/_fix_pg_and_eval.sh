#!/usr/bin/env bash
set -euo pipefail

# 1) 清掉占满的 PG 连接（用 postgres 超户）
echo 1 | sudo -S -u postgres psql -d agentloom_prod -v ON_ERROR_STOP=1 <<'SQL'
SELECT count(*) AS before FROM pg_stat_activity WHERE datname='agentloom_prod';
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE datname = 'agentloom_prod' AND pid <> pg_backend_pid();
SELECT count(*) AS after FROM pg_stat_activity WHERE datname='agentloom_prod';
SQL

# 2) 重启 agentloom，避免服务进程继续泄漏 aborted 事务
echo 1 | sudo -S systemctl restart agentloom
sleep 2
systemctl is-active agentloom

# 3) patch：close 时 rollback；resolve_checkpoint 进程内缓存
python3 <<'PY'
from pathlib import Path

# db.py close rollback
p = Path('/home/bysx/agentloom/src/agentloom/db.py')
t = p.read_text()
if 'def close(self) -> None:\n        try:\n            self._conn.rollback()' not in t:
    t = t.replace(
        '    def close(self) -> None:\n        self._conn.close()\n',
        '    def close(self) -> None:\n        try:\n            self._conn.rollback()\n        except Exception:\n            pass\n        self._conn.close()\n',
        1,
    )
    p.write_text(t)
    print('patched db.PgConnection.close')
else:
    print('db close already patched')

# inference resolve cache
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
        raise SystemExit('resolve_checkpoint block missing')
    t = t.replace(old, new, 1)
    p.write_text(t)
    print('patched inference resolve cache')
else:
    print('resolve cache already present')
PY

set -a; . /home/bysx/.agentloom.env; set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom
PY=/home/bysx/agentloom/.venv/bin/python

echo "=== PG after cleanup ==="
"$PY" - <<'PY'
from agentloom import db
c=db.open_db()
print(dict(c.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='agentloom_prod'").fetchone()))
c.close()
PY

echo "=== smoke eval limit 3 ==="
CKPT=$(awk -F'\t' '$1=="intimate-v4-hf"{print $3; exit}' /home/bysx/nayeli-work/agentloom_rank/ckpt_map.tsv)
echo CKPT=$CKPT
"$AL" eval --suite bfcl-simple-python --target local --checkpoint "$CKPT" --split test --limit 3 --concurrency 1

echo "=== start full batch LIMIT=40 ==="
cp /tmp/_batch_agentloom_eval.sh /home/bysx/nayeli-work/_batch_agentloom_eval.sh 2>/dev/null || true
pkill -f '_batch_agentloom_eval.sh' 2>/dev/null || true
sleep 1
export LIMIT=40
# force re-eval of previously broken runs
export FORCE_REEVAL=0
nohup env LIMIT=40 bash /home/bysx/nayeli-work/_batch_agentloom_eval.sh \
  > /home/bysx/nayeli-work/agentloom_rank/nohup_outer.log 2>&1 &
echo PID=$!
sleep 8
tail -20 /home/bysx/nayeli-work/agentloom_rank/batch_eval.log || true
