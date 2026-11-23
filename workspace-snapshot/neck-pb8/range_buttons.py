#!/usr/bin/env python3
"""Two buttons that widen or narrow the neck swing, written straight into the chip."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pyocd.core.helpers import ConnectHelper

ADDR_A = 0x1FFE0002
ADDR_B = 0x1FFE0004
LO, HI = 700, 2300
STEP = 80
state = {"a": 1000, "b": 2000}
lock = threading.Lock()

PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>脖子范围</title>
<style>
body{margin:0;background:#1e1e1e;color:#eee;font:20px/1.4 -apple-system,sans-serif;
  display:flex;min-height:100vh;align-items:center;justify-content:center}
main{width:min(420px,92vw);display:flex;flex-direction:column;gap:16px}
h1{font-size:22px;font-weight:600;margin:0}
p{margin:0;color:#aaa;font-size:16px}
.row{display:flex;gap:12px}
button{flex:1;height:88px;border:0;border-radius:12px;font-size:22px;font-weight:600;cursor:pointer}
.small{background:#3a3a3a;color:#fff}
.big{background:#d4d4d4;color:#111}
button:active{transform:scale(0.98)}
#num{font-variant-numeric:tabular-nums;font-size:28px;font-weight:600}
</style></head><body>
<main>
  <h1>摆动范围</h1>
  <div id="num">…</div>
  <p id="deg"></p>
  <div class="row">
    <button class="small" onclick="nudge(-1)">小一点</button>
    <button class="big" onclick="nudge(1)">大一点</button>
  </div>
</main>
<script>
function show(s){
  document.getElementById('num').textContent = s.a + '  ↔  ' + s.b;
  document.getElementById('deg').textContent = '大约相差 ' + s.deg + ' 度';
}
async function load(){ show(await (await fetch('/state')).json()); }
async function nudge(dir){
  const r = await fetch('/nudge?dir='+dir, {method:'POST'});
  show(await r.json());
}
load();
</script></body></html>
"""


def degrees(a, b):
    return int(round((b - a) * 180 / 2000))


_session = ConnectHelper.session_with_chosen_probe(
    unique_id="37FF71064E573436FE1A1043",
    options={"target_override": "hc32f4a0xi", "connect_mode": "attach"},
)
_session.open()
_target = _session.target


def write_chip(a, b):
    _target.write16(ADDR_A, a)
    _target.write16(ADDR_B, b)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, kind):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/state"):
            with lock:
                payload = dict(state, deg=degrees(state["a"], state["b"]))
            self._send(200, json.dumps(payload), "application/json")
            return
        self._send(200, PAGE, "text/html; charset=utf-8")

    def do_POST(self):
        if not self.path.startswith("/nudge"):
            self._send(404, "", "text/plain")
            return
        direction = 1 if "dir=1" in self.path else -1
        with lock:
            a = state["a"] - STEP * direction
            b = state["b"] + STEP * direction
            if b - a < 200:
                a, b = state["a"], state["b"]
            a = max(LO, min(a, 1500))
            b = min(HI, max(b, 1500))
            if b - a < 200:
                a, b = state["a"], state["b"]
            try:
                write_chip(a, b)
            except Exception as exc:
                self._send(500, str(exc), "text/plain")
                return
            state["a"], state["b"] = a, b
            payload = dict(state, deg=degrees(a, b))
        self._send(200, json.dumps(payload), "application/json")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8911), Handler).serve_forever()
