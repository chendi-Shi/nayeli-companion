#!/usr/bin/env python3
"""Patch agentloom: external train register/finish + CLI + optional API."""
from __future__ import annotations

from pathlib import Path

ROOT = Path("/home/bysx/agentloom/src/agentloom")

JOBS_BLOCK = '''
def register_external_job(
    conn,
    *,
    name: str,
    base_model: str,
    datasets: list[str] | None = None,
    config: dict[str, Any] | None = None,
    project_id: str = db.DEFAULT_PROJECT_ID,
    data_path: str = "",
    note: str = "",
) -> dict[str, Any]:
    """登记外部训练任务：直接标为 running，不启动平台训练线程。"""
    job_id = db.new_id("job")
    cfg = {
        "datasets": list(datasets or []),
        "splits": ["train", "dev"],
        "external": True,
        "note": note,
        **(config or {}),
    }
    now = db.utcnow()
    conn.execute(
        "INSERT INTO train_jobs (id, name, base_model, config, status, data_path, created_at, started_at, project_id) "
        "VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?)",
        (job_id, name, base_model, db.dumps(cfg), data_path or "", now, now, project_id),
    )
    db.add_lineage(
        conn,
        entity="train_job",
        entity_id=job_id,
        action="register_external",
        detail={"base_model": base_model, "datasets": list(datasets or []), "external": True},
    )
    conn.commit()
    return get_job(conn, job_id)


def finish_external_job(
    conn,
    job_id: str,
    *,
    adapter_dir: str | Path | None = None,
    steps: int = 0,
    loss: float | None = None,
    train_samples: int = 0,
    train_hash: str = "",
    note: str = "",
    metrics: dict[str, Any] | None = None,
    fail: bool = False,
    error: str = "",
) -> dict[str, Any]:
    """外部训练完成：注册 checkpoint（或标记失败），不跑平台训练线程。"""
    job = get_job(conn, job_id)
    if job["status"] not in ("running", "queued"):
        raise ValueError(f"job {job_id} status={job['status']}，无法 finish")
    if fail:
        conn.execute(
            "UPDATE train_jobs SET status = 'failed', finished_at = ?, error = ? WHERE id = ?",
            (db.utcnow(), error or "external train failed", job_id),
        )
        db.add_lineage(
            conn,
            entity="train_job",
            entity_id=job_id,
            action="finish_external_failed",
            detail={"error": error or "external train failed"},
        )
        conn.commit()
        return get_job(conn, job_id)

    if not adapter_dir:
        raise ValueError("finish 需要 adapter_dir（或 --fail）")
    adapter_path = Path(adapter_dir).expanduser().resolve()
    if not adapter_path.is_dir():
        raise FileNotFoundError(f"adapter_dir not found: {adapter_path}")

    digest, size = adapter_digest(adapter_path)
    ckpt_id = db.new_id("ckpt")
    adapter_uri = ""
    try:
        import io
        import zipfile

        from .. import storage as storage_mod

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(adapter_path.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(adapter_path).as_posix())
        adapter_uri = storage_mod.from_env().put(buffer.getvalue())
    except Exception:
        adapter_uri = ""

    meta: dict[str, Any] = {
        "steps": int(steps),
        "last_loss": loss,
        "first_loss": loss,
        "mean_last10": loss,
        "adapter_bytes": size,
        "external": True,
        **(metrics or {}),
    }
    cfg = job.get("config") or {}
    note_text = note or f"external LoRA steps={steps} loss={loss}"
    conn.execute(
        "INSERT INTO checkpoints (id, job_id, base_model, adapter_path, params, train_samples, train_hash,"
        " sha256, metrics, note, created_at, adapter_uri, project_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ckpt_id,
            job_id,
            job["base_model"],
            str(adapter_path),
            int(meta.get("trainable_params") or 0),
            int(train_samples),
            train_hash or str(cfg.get("data_hash") or ""),
            digest,
            db.dumps(meta),
            note_text,
            db.utcnow(),
            adapter_uri,
            job.get("project_id") or db.DEFAULT_PROJECT_ID,
        ),
    )
    conn.execute(
        "UPDATE train_jobs SET status = 'completed', finished_at = ?, checkpoint_id = ?, metrics = ? WHERE id = ?",
        (db.utcnow(), ckpt_id, db.dumps(meta), job_id),
    )
    db.add_lineage(
        conn,
        entity="checkpoint",
        entity_id=ckpt_id,
        action="create",
        detail={"job": job_id, "sha256": digest, "external": True},
    )
    conn.commit()
    return get_job(conn, job_id)


'''

CLI_FUNCS = '''
def cmd_train_register(args) -> int:
    conn = _conn(args)
    datasets = [d.strip() for d in (args.datasets or "").split(",") if d.strip()]
    job = train_jobs.register_external_job(
        conn,
        name=args.name,
        base_model=args.base_model,
        datasets=datasets,
        data_path=getattr(args, "data_file", "") or "",
        config={"data_file": getattr(args, "data_file", "") or ""},
        note=getattr(args, "note", "") or "",
    )
    conn.close()
    # 只打 job id，方便脚本 JOB=$(agentloom train register ...)
    print(job["id"])
    return 0


def cmd_train_finish(args) -> int:
    conn = _conn(args)
    try:
        job = train_jobs.finish_external_job(
            conn,
            args.id,
            adapter_dir=args.adapter_dir or None,
            steps=int(args.steps or 0),
            loss=args.loss,
            train_samples=int(args.train_samples or 0),
            train_hash=args.train_hash or "",
            note=args.note or "",
            fail=bool(args.fail),
            error=args.error or "",
        )
    except (KeyError, ValueError, FileNotFoundError) as exc:
        print(f"失败: {exc}", file=sys.stderr)
        return 1
    m = job.get("metrics") or {}
    print(
        f"{job['id']}  {job['status']}  checkpoint={job.get('checkpoint_id') or '-'}  "
        f"steps={m.get('steps')}  last_loss={m.get('last_loss')}"
    )
    if job.get("checkpoint_id"):
        print(f"评测: agentloom eval --suite refund-golden --target local --checkpoint {job['checkpoint_id']} --split test")
    conn.close()
    return 0


'''

CLI_PARSERS = '''
    p_treg = train_sub.add_parser("register", help="登记外部训练任务（不启动平台线程）")
    p_treg.add_argument("--name", required=True)
    p_treg.add_argument("--base-model", required=True)
    p_treg.add_argument("--datasets", default="", help="逗号分隔；可空，仅作展示/溯源")
    p_treg.add_argument("--data-file", default="", help="外部 JSONL 路径，写入 data_path")
    p_treg.add_argument("--note", default="")
    p_treg.set_defaults(func=cmd_train_register)

    p_tfin = train_sub.add_parser("finish", help="外部训练完成：注册 checkpoint")
    p_tfin.add_argument("--id", required=True, help="register 返回的 job id")
    p_tfin.add_argument("--adapter-dir", default="", help="adapter 目录（非 --fail 时必填）")
    p_tfin.add_argument("--steps", type=int, default=0)
    p_tfin.add_argument("--loss", type=float, default=None)
    p_tfin.add_argument("--train-samples", type=int, default=0)
    p_tfin.add_argument("--train-hash", default="")
    p_tfin.add_argument("--note", default="")
    p_tfin.add_argument("--fail", action="store_true", help="标记任务失败，不注册 checkpoint")
    p_tfin.add_argument("--error", default="")
    p_tfin.set_defaults(func=cmd_train_finish)

'''

API_FUNC = '''
def api_train_job_finish(req) -> dict[str, Any]:
    """外部训练完成回调：POST /api/training/jobs/{id}/finish"""
    body = req.body or {}
    job_id = req.params["job_id"]
    try:
        if body.get("fail"):
            return train_jobs.finish_external_job(
                req.conn,
                job_id,
                fail=True,
                error=str(body.get("error") or "external train failed"),
            )
        adapter = body.get("adapter_dir") or body.get("adapter_path")
        if not adapter:
            raise ApiError(400, "缺少 adapter_dir")
        return train_jobs.finish_external_job(
            req.conn,
            job_id,
            adapter_dir=adapter,
            steps=int(body.get("steps") or 0),
            loss=body.get("loss"),
            train_samples=int(body.get("train_samples") or 0),
            train_hash=str(body.get("train_hash") or ""),
            note=str(body.get("note") or ""),
            metrics=body.get("metrics") if isinstance(body.get("metrics"), dict) else None,
        )
    except KeyError as exc:
        raise ApiError(404, str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise ApiError(400, str(exc)) from exc


'''


def backup(path: Path) -> None:
    bak = path.with_suffix(path.suffix + ".bak_exttrain")
    if not bak.exists():
        bak.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"backup → {bak}")


def patch_jobs() -> None:
    path = ROOT / "training" / "jobs.py"
    backup(path)
    text = path.read_text(encoding="utf-8")
    if "def register_external_job(" in text:
        print("jobs.py already has register_external_job")
        return
    marker = "def start_job("
    if marker not in text:
        raise SystemExit("jobs.py: start_job marker missing")
    path.write_text(text.replace(marker, JOBS_BLOCK + marker, 1), encoding="utf-8")
    print("patched jobs.py")


def patch_cli() -> None:
    path = ROOT / "cli.py"
    backup(path)
    text = path.read_text(encoding="utf-8")
    if "def cmd_train_register(" in text:
        print("cli.py already has cmd_train_register")
    else:
        marker = "def cmd_train_jobs(args) -> int:"
        if marker not in text:
            raise SystemExit("cli.py: cmd_train_jobs marker missing")
        text = text.replace(marker, CLI_FUNCS + marker, 1)
    if 'train_sub.add_parser("register"' in text:
        print("cli.py already has register parser")
    else:
        marker = 'p_tj = train_sub.add_parser("jobs", help="列出训练任务")'
        if marker not in text:
            raise SystemExit("cli.py: jobs parser marker missing")
        text = text.replace(marker, CLI_PARSERS + "\n    " + marker, 1)
    path.write_text(text, encoding="utf-8")
    print("patched cli.py")


def patch_server() -> None:
    path = ROOT / "server.py"
    backup(path)
    text = path.read_text(encoding="utf-8")
    if "def api_train_job_finish(" in text:
        print("server.py already has api_train_job_finish")
    else:
        marker = "def api_train_log(req) -> dict[str, Any]:"
        if marker not in text:
            raise SystemExit("server.py: api_train_log marker missing")
        text = text.replace(marker, API_FUNC + marker, 1)
    route = '("/api/training/jobs/(?P<job_id>[\\w.-]+)/finish$"), api_train_job_finish),'
    if "api_train_job_finish)," in text and "/finish$" in text:
        print("server.py finish route already present")
    else:
        marker = '    ("GET", re.compile(r"^/api/training/jobs/(?P<job_id>[\\w.-]+)/log$"), api_train_log),'
        if marker not in text:
            raise SystemExit("server.py: log route marker missing")
        insert = (
            '    ("GET", re.compile(r"^/api/training/jobs/(?P<job_id>[\\w.-]+)/log$"), api_train_log),\n'
            '    ("POST", re.compile(r"^/api/training/jobs/(?P<job_id>[\\w.-]+)/finish$"), api_train_job_finish),'
        )
        text = text.replace(marker, insert, 1)
    path.write_text(text, encoding="utf-8")
    print("patched server.py")


def main() -> None:
    patch_jobs()
    patch_cli()
    patch_server()
    print("DONE")


if __name__ == "__main__":
    main()
