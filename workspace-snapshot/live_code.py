#!/usr/bin/env python3
"""Live code viewer: watches a file and shows edits (added/removed lines) in the browser."""
import html
import http.server
import os
import socketserver
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", "8899"))

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>live: %s</title>
<style>
body{background:#1e1e1e;color:#d4d4d4;font:13px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;margin:0}
header{position:sticky;top:0;background:#252526;padding:8px 14px;border-bottom:1px solid #333;display:flex;gap:14px;align-items:center;z-index:2}
header b{color:#fff;font-size:13px}
header span{color:#888;font-size:12px}
pre{margin:0;padding:8px 0}
.line{display:flex;white-space:pre-wrap;word-break:break-word}
.no{width:52px;flex:none;text-align:right;padding-right:12px;color:#555;user-select:none}
.txt{padding-right:16px}
.add{background:#12351f}.add .txt{color:#a6e3a1}
.del{background:#3a1d1d}.del .txt{color:#f38ba8}
.hdr{color:#666;font-style:italic}
a{color:#89b4fa;text-decoration:none;font-size:12px}
</style></head><body>
<header><b>%s</b><span id="st">loading…</span><a href="/">refresh</a></header>
<pre id="out"></pre>
<script>
let prev = null;
function diff(a, b){
  const n=a.length, m=b.length;
  const dp=Array.from({length:n+1},()=>new Array(m+1).fill(0));
  for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)
    dp[i][j] = a[i]===b[j] ? dp[i+1][j+1]+1 : Math.max(dp[i+1][j], dp[i][j+1]);
  const out=[]; let i=0,j=0;
  while(i<n&&j<m){
    if(a[i]===b[j]){out.push([' ',a[i]]);i++;j++;}
    else if(dp[i+1][j]>=dp[i][j+1]){out.push(['-',a[i]]);i++;}
    else {out.push(['+',b[j]]);j++;}
  }
  while(i<n) out.push(['-',a[i++]]);
  while(j<m) out.push(['+',b[j++]]);
  return out;
}
async function tick(){
  const r = await fetch('/file?t='+Date.now());
  const text = await r.text();
  const lines = text.split('\\n');
  const st = document.getElementById('st');
  st.textContent = lines.length+' lines · '+new Date().toLocaleTimeString();
  const out = document.getElementById('out');
  if(prev === null){
    out.innerHTML = lines.map((l,i)=>`<div class="line"><span class="no">${i+1}</span><span class="txt">${esc(l)}</span></div>`).join('');
  } else {
    const d = diff(prev, lines);
    let num = 1;
    out.innerHTML = d.map(([k,l])=>{
      const cls = k==='+'?'add':k==='-'?'del':'';
      const n = k==='-'?'':(num++);
      return `<div class="line ${cls}"><span class="no">${n}</span><span class="txt">${esc(l)}</span></div>`;
    }).join('');
  }
  prev = lines;
  setTimeout(tick, 1500);
}
function esc(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
tick();
</script></body></html>"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/file":
            target = ROOT / (urllib.parse.parse_qs(u.query).get("f", ["gen_intimate.py"])[0] or "gen_intimate.py")
            data = target.read_text(encoding="utf-8", errors="ignore") if target.exists() else "(missing)"
            body = data.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        name = (urllib.parse.parse_qs(u.query).get("f", ["gen_intimate.py"])[0]) or "gen_intimate.py"
        page = PAGE % (html.escape(name), html.escape(name))
        body = page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with socketserver.TCPServer(("127.0.0.1", PORT), Handler) as httpd:
        print(f"http://127.0.0.1:{PORT}/")
        httpd.serve_forever()
