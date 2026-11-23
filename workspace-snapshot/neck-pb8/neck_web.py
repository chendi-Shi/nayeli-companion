#!/usr/bin/env python3
"""Resident neck controller.

Holds a debug session open and writes the target pulse into RAM.
The firmware keeps running and copies that pulse onto PB8.
`release` closes the session and leaves the firmware in control.

    python3 neck_web.py [--port 8911]
"""
import argparse
import atexit
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pyocd.core.helpers import ConnectHelper

PROBE = "37FF71064E573436FE1A1043"
TARGET = "hc32f4a0xi"
ADDR_POS = 0x1FFE0002
ADDR_MODE = 0x1FFE0004
MODE_HOLD = 0
MODE_SWEEP = 1
LO_US, HI_US = 500, 2500

lock = threading.Lock()
state = {"pos": 1500, "mode": MODE_HOLD, "released": False}


class Neck:
    def __init__(self):
        self.session = ConnectHelper.session_with_chosen_probe(
            unique_id=PROBE,
            options={"target_override": TARGET, "connect_mode": "attach"},
        )
        self.session.open()
        self.target = self.session.target
        state["pos"] = self.target.read16(ADDR_POS) or 1500
        state["mode"] = self.target.read16(ADDR_MODE)

    def write(self, pos, mode):
        pos = max(LO_US, min(HI_US, int(pos)))
        mode = MODE_SWEEP if int(mode) == MODE_SWEEP else MODE_HOLD
        self.target.write16(ADDR_POS, pos)
        self.target.write16(ADDR_MODE, mode)
        state["pos"], state["mode"] = pos, mode
        return pos, mode

    def release(self):
        if state["released"]:
            return
        self.session.close()
        state["released"] = True


neck = None

PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>脖子控制</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{margin:0;background:#141414;color:#eee;font:17px/1.5 -apple-system,sans-serif;
  display:flex;min-height:100vh;align-items:center;justify-content:center}
main{width:min(460px,92vw)}
h1{font-size:20px;font-weight:600;margin:0 0 4px}
p{margin:0 0 18px;color:#8a8a8a;font-size:14px}
.axis{margin-bottom:22px}
.lbl{display:flex;justify-content:space-between;font-variant-numeric:tabular-nums;margin-bottom:6px}
.lbl b{font-weight:600}
input[type=range]{width:100%;height:34px;accent-color:#e8e8e8}
.row{display:flex;gap:10px;margin-top:22px}
button{flex:1;height:46px;border:0;border-radius:10px;font-size:15px;font-weight:600;cursor:pointer}
.ghost{background:#2c2c2c;color:#ddd}
.warn{background:#7a2e2e;color:#fff}
.done{color:#7ad17a;font-size:14px;margin-top:14px}
</style></head><body>
<main>
  <h1>脖子控制</h1>
  <p id="hint">拖动滑块，B08 会转到对应位置。点「慢慢摆」才会来回转。</p>
  <div class="axis">
    <div class="lbl"><span>位置</span><b><span id="v">--</span> µs</b></div>
    <input id="s" type="range" min="500" max="2500" step="10" value="1500">
  </div>
  <div class="row">
    <button class="ghost" onclick="center()">回中</button>
    <button class="ghost" onclick="sweep()">慢慢摆</button>
    <button class="ghost" onclick="hold()">停住</button>
  </div>
  <div class="row">
    <button class="warn" onclick="release()">交回固件</button>
  </div>
  <div class="done" id="done"></div>
</main>
<script>
const s=document.getElementById('s');
const v=document.getElementById('v');
function paint(pos){ s.value=pos; v.textContent=pos; }
async function push(mode){
  v.textContent=s.value;
  await fetch('/set?pos='+s.value+'&mode='+mode,{method:'POST'});
}
let t=null;
function debounced(){ clearTimeout(t); t=setTimeout(()=>push(0),60); }
s.oninput=debounced;
async function load(){
  const r=await (await fetch('/state')).json();
  paint(r.pos);
  if(r.released){ document.getElementById('done').textContent='页面已断开，板子继续自己跑'; }
}
async function center(){ paint(1500); await push(0); }
async function sweep(){ await push(1); }
async function hold(){ await push(0); }
async function release(){
  await fetch('/release',{method:'POST'});
  document.getElementById('done').textContent='已交回固件，页面不再控制';
  document.getElementById('hint').textContent='固件已恢复自动扫描';
}
load();
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, kind="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/state"):
            with lock:
                payload = dict(state)
            self._send(200, json.dumps(payload), "application/json")
            return
        self._send(200, PAGE)

    def do_POST(self):
        if state["released"]:
            self._send(409, "released", "text/plain")
            return
        if self.path.startswith("/set"):
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            try:
                pos = int(float(params.get("pos", state["pos"])))
                mode = int(float(params.get("mode", state["mode"])))
                with lock:
                    pos, mode = neck.write(pos, mode)
            except Exception as exc:
                self._send(500, str(exc), "text/plain")
                return
            self._send(200, json.dumps({"pos": pos, "mode": mode}), "application/json")
            return
        if self.path.startswith("/release"):
            with lock:
                neck.release()
            self._send(200, json.dumps({"released": True}), "application/json")
            return
        self._send(404, "", "text/plain")


def cleanup():
    try:
        if neck is not None and not state["released"]:
            neck.release()
    except Exception:
        pass


def main():
    global neck
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8911)
    args = ap.parse_args()
    neck = Neck()
    atexit.register(cleanup)
    print(f"neck control on http://127.0.0.1:{args.port}  (Ctrl-C 交回固件)")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
