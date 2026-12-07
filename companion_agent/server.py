#!/usr/bin/env python3
"""Companion agent HTTP API (stdlib only).

  POST /v1/jobs              -> {job_id}
  GET  /v1/jobs/{id}         -> {status, brief}
  GET  /v1/proactive         -> {status, brief?}
  GET  /v1/relationship      -> scores / stage
  POST /v1/memory/sync       -> merge shareable facts
  POST /v1/brief             -> sync brief (debug)
  POST /v1/reply             -> brief + PersonaReply text (Telegram helper)

Bind: AGENT_HOST / AGENT_PORT (default 0.0.0.0:8765).
"""
from __future__ import annotations

import json
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from . import agenda
from . import memory_layers as mem_layers
from . import relationship as rel
from .agent import run_agent
from .persona_reply import render_reply

_jobs: Dict[str, Dict[str, Any]] = {}
_lock = threading.Lock()


def _new_job(
    text: str,
    memory_context: str,
    shareable: list | None = None,
    chat_id: Optional[str] = None,
) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "brief": None,
            "log": [],
            "error": None,
            "chat_id": chat_id,
        }

    def worker():
        with _lock:
            job = _jobs.get(job_id)
            if not job:
                return
            job["status"] = "running"
        log_lines: list = []
        try:
            if shareable:
                mem_layers.sync_shareable_from_board(shareable, chat_id=chat_id)
            brief = run_agent(
                text, memory_context, log_lines=log_lines, chat_id=chat_id
            )
            brief = dict(brief or {})
            brief["job_id"] = job_id
            for k in (
                "reply", "message", "speech", "utterance", "assistant",
                "say", "spoken", "dialogue", "response", "text", "content",
            ):
                brief.pop(k, None)
            with _lock:
                job = _jobs.get(job_id)
                if job:
                    job["status"] = "done"
                    job["brief"] = brief
                    job["log"] = log_lines
        except Exception as e:
            with _lock:
                job = _jobs.get(job_id)
                if job:
                    job["status"] = "error"
                    job["error"] = str(e)
                    job["log"] = log_lines + [traceback.format_exc()[-500:]]

    threading.Thread(target=worker, daemon=True, name=f"job-{job_id}").start()
    return job_id


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print(f"[companion_agent] {self.address_string()} {fmt % args}")

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _send(self, code: int, obj: Any):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        chat_id = (qs.get("chat_id") or [None])[0]

        if path in ("/health", "/v1/health"):
            self._send(200, {"ok": True})
            return
        if path in ("/v1/proactive", "/proactive"):
            item = agenda.take_proactive(chat_id=chat_id)
            if not item:
                self._send(200, {"status": "empty"})
                return
            self._send(200, item)
            return
        if path in ("/v1/relationship", "/relationship"):
            st = rel.load(chat_id)
            self._send(200, {
                "score": st.get("score"),
                "stage": st.get("stage"),
                "conflict": st.get("conflict"),
                "presence": rel.presence_mode(st),
                "summary": rel.summary_line(st),
                "chat_id": st.get("chat_id"),
            })
            return
        if path in ("/v1/memory", "/memory"):
            self._send(200, mem_layers.load(chat_id))
            return
        if path.startswith("/v1/jobs/"):
            job_id = path.split("/v1/jobs/", 1)[1]
            with _lock:
                job = _jobs.get(job_id)
                if not job:
                    self._send(404, {"error": "not_found"})
                    return
                out = {
                    "job_id": job["job_id"],
                    "status": job["status"],
                    "brief": job.get("brief"),
                    "error": job.get("error"),
                }
                if self.headers.get("X-Debug-Log"):
                    out["log"] = job.get("log") or []
            self._send(200, out)
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        data = self._read_json()
        text = str(data.get("text") or "")[:500]
        memory_context = str(data.get("memory_context") or "")[:800]
        chat_id = data.get("chat_id")
        if chat_id is not None:
            chat_id = str(chat_id)
        shareable = data.get("shareable_facts")
        if not isinstance(shareable, list):
            shareable = None

        if path in ("/v1/jobs", "/jobs"):
            if not text.strip():
                self._send(400, {"error": "text_required"})
                return
            job_id = _new_job(text, memory_context, shareable, chat_id=chat_id)
            self._send(202, {"job_id": job_id, "status": "queued"})
            return

        if path in ("/v1/memory/sync", "/memory/sync"):
            facts = data.get("facts") or shareable or []
            if not isinstance(facts, list):
                facts = []
            mem_layers.sync_shareable_from_board(facts, chat_id=chat_id)
            self._send(200, {"ok": True, "memory": mem_layers.load(chat_id)})
            return

        if path in ("/v1/brief", "/brief", "/v1"):
            log_lines: list = []
            if shareable:
                mem_layers.sync_shareable_from_board(shareable, chat_id=chat_id)
            brief = run_agent(
                text, memory_context, log_lines=log_lines, chat_id=chat_id
            )
            brief = dict(brief or {})
            for k in ("reply", "speech", "message", "utterance"):
                brief.pop(k, None)
            self._send(200, brief)
            return

        if path in ("/v1/reply", "/reply"):
            # Sync helper for Telegram / demos: brain + mouth in one call.
            log_lines: list = []
            if shareable:
                mem_layers.sync_shareable_from_board(shareable, chat_id=chat_id)
            brief = run_agent(
                text, memory_context, log_lines=log_lines, chat_id=chat_id
            )
            brief = dict(brief or {})
            for k in ("reply", "speech", "message", "utterance", "content"):
                brief.pop(k, None)
            spoken = ""
            if brief.get("decision") != "hold_silence":
                spoken = render_reply(text, brief, chat_id=chat_id)
                rel.mark_her_reply(chat_id)
            self._send(200, {
                "brief": brief,
                "reply_text": spoken,
                "log": log_lines,
            })
            return

        if path in ("/v1/agenda/tick", "/agenda/tick"):
            reason = agenda.tick_once(chat_id=chat_id)
            self._send(200, {"tick": reason or "noop"})
            return

        self._send(404, {"error": "not_found"})


def main():
    import os

    host = os.environ.get("AGENT_HOST", "0.0.0.0")
    port = int(os.environ.get("AGENT_PORT", "8765"))
    agenda.start_background_tick()
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(
        f"[companion_agent] listening on http://{host}:{port}  "
        f"(jobs + proactive + relationship + /v1/reply)"
    )
    httpd.serve_forever()


if __name__ == "__main__":
    main()
