"""Telegram Bot API long-poll channel (stdlib urllib; no third-party SDK)."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import agenda
from . import relationship as rel
from .agent import run_agent
from .persona_reply import render_reply

API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    pass


class TelegramBot:
    def __init__(self, token: Optional[str] = None):
        self.token = (token or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
        if not self.token:
            raise TelegramError(
                "TELEGRAM_BOT_TOKEN missing — set env or pass token="
            )
        self.offset = 0
        self._stop = threading.Event()
        self._proactive_started = False

    def _call(self, method: str, **params) -> Any:
        url = f"{API}/bot{self.token}/{method}"
        data = urllib.parse.urlencode(
            {k: v for k, v in params.items() if v is not None}
        ).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                payload = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            raise TelegramError(f"HTTP {e.code}: {body}") from e
        except Exception as e:
            raise TelegramError(str(e)) from e
        if not payload.get("ok"):
            raise TelegramError(str(payload.get("description") or payload))
        return payload.get("result")

    def send_message(self, chat_id: int | str, text: str) -> Any:
        text = (text or "").strip()
        if not text:
            return None
        return self._call(
            "sendMessage",
            chat_id=str(chat_id),
            text=text[:4000],
        )

    def get_updates(self, timeout: int = 25) -> List[dict]:
        result = self._call(
            "getUpdates",
            offset=self.offset,
            timeout=timeout,
            allowed_updates=json.dumps(["message"]),
        )
        updates = result if isinstance(result, list) else []
        for u in updates:
            self.offset = max(self.offset, int(u.get("update_id", 0)) + 1)
        return updates

    def handle_text(
        self,
        chat_id: str,
        text: str,
        *,
        send: bool = True,
    ) -> Dict[str, Any]:
        """Run agent → delay/silence → PersonaReply → optional send."""
        log: List[str] = []
        brief = run_agent(text, "", log_lines=log, chat_id=chat_id)
        brief = dict(brief or {})
        for k in ("reply", "message", "speech", "utterance", "content"):
            brief.pop(k, None)

        out: Dict[str, Any] = {
            "chat_id": chat_id,
            "brief": brief,
            "log": log,
            "reply_text": "",
            "held": False,
            "delayed_s": 0.0,
        }

        if brief.get("decision") == "hold_silence":
            out["held"] = True
            log.append("channel: hold_silence → no send")
            return out

        delay = float(brief.get("reply_delay_s") or 0)
        # Cap sleep for safety even in prod env misconfig during interactive loop
        max_delay = float(os.environ.get("COMPANION_MAX_DELAY_S", "120"))
        delay = min(max(0.0, delay), max_delay)
        out["delayed_s"] = delay
        if delay > 0:
            log.append(f"channel: sleep {delay:.1f}s")
            time.sleep(delay)

        spoken = render_reply(text, brief, chat_id=chat_id)
        out["reply_text"] = spoken
        if spoken and send:
            self.send_message(chat_id, spoken)
            rel.mark_her_reply(chat_id)
        return out

    def start_proactive_loop(self, interval_s: float = 30.0) -> None:
        if self._proactive_started:
            return
        self._proactive_started = True
        agenda.start_background_tick()

        def loop():
            while not self._stop.is_set():
                try:
                    item = agenda.take_proactive()
                    if item and item.get("status") == "ready":
                        cid = str(item.get("chat_id") or "default")
                        if cid == "default":
                            time.sleep(interval_s)
                            continue
                        brief = dict(item.get("brief") or {})
                        spoken = render_reply("", brief, chat_id=cid)
                        if spoken:
                            self.send_message(cid, spoken)
                            rel.mark_her_reply(cid)
                            print(f"[telegram] proactive → {cid}: {spoken[:80]}")
                except Exception as e:
                    print(f"[telegram] proactive error: {e}")
                self._stop.wait(interval_s)

        threading.Thread(target=loop, daemon=True, name="tg-proactive").start()

    def run_forever(
        self,
        on_update: Optional[Callable[[dict], None]] = None,
    ) -> None:
        print("[telegram] long-poll started")
        self.start_proactive_loop()
        while not self._stop.is_set():
            try:
                updates = self.get_updates(timeout=25)
            except TelegramError as e:
                print(f"[telegram] getUpdates: {e}")
                time.sleep(3)
                continue
            for u in updates:
                if on_update:
                    on_update(u)
                    continue
                msg = u.get("message") or {}
                text = (msg.get("text") or "").strip()
                chat = msg.get("chat") or {}
                chat_id = chat.get("id")
                if not text or chat_id is None:
                    continue
                if text.startswith("/start"):
                    self.send_message(
                        chat_id,
                        "hi — I'm Nayeli. Say anything; I'll answer when I can.",
                    )
                    continue
                try:
                    result = self.handle_text(str(chat_id), text, send=True)
                    if result.get("held"):
                        print(f"[telegram] held silence chat={chat_id}")
                    else:
                        print(
                            f"[telegram] chat={chat_id} "
                            f"delay={result.get('delayed_s')} "
                            f"→ {(result.get('reply_text') or '')[:80]}"
                        )
                except Exception as e:
                    print(f"[telegram] handle error: {e}")
                    # TG-07 degradation: never crash the poller
                    try:
                        self.send_message(
                            chat_id,
                            "mm, my head's fuzzy for a sec — try again?",
                        )
                    except Exception:
                        pass

    def stop(self) -> None:
        self._stop.set()
