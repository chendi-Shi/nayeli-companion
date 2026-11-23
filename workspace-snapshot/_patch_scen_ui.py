#!/usr/bin/env python3
"""Group bed scenarios under a visual divider in nayeli-demo index.html."""
from pathlib import Path
import re

p = Path("/home/bysx/nayeli-demo/index.html")
t = p.read_text(encoding="utf-8")
bak = p.with_suffix(".html.bak_bed")
if not bak.exists():
    bak.write_text(t, encoding="utf-8")

# CSS for section label
if ".scen-sec" not in t:
    t = t.replace(
        "  .scen{\n",
        "  .scen-sec{font-size:11px; letter-spacing:.4px; color:var(--mute); padding:10px 4px 4px; font-weight:600}\n"
        "  .scen{\n",
        1,
    )

old = """function renderScenarios(list){
  const box = $('#scenlist');
  box.innerHTML = '';
  for (const s of list){
    const b = document.createElement('button');
    b.className = 'scen';
"""

# find actual function - may have slight differences
m = re.search(r"function renderScenarios\(list\)\{[\s\S]*?box\.innerHTML = '';\s*for \(const s of list\)\{", t)
if not m:
    print("renderScenarios not found; skip UI group")
    p.write_text(t, encoding="utf-8")
    raise SystemExit(0)

# Replace the for-loop start to insert section headers
new_fn_head = """function renderScenarios(list){
  const box = $('#scenlist');
  box.innerHTML = '';
  let lastSec = '';
  for (const s of list){
    const isBed = String(s.id || '').startsWith('bed_') || String(s.zh || '').includes('床上');
    const sec = isBed ? '床上阶段' : '日常';
    if (sec !== lastSec) {
      const h = document.createElement('div');
      h.className = 'scen-sec';
      h.textContent = sec;
      box.appendChild(h);
      lastSec = sec;
    }
"""

t2 = t[: m.start()] + new_fn_head + t[m.end() :]
# The old code had `for (const s of list){` already consumed in match end - new_fn_head includes the for line and opens block; good.

p.write_text(t2, encoding="utf-8")
print("patched renderScenarios grouping")
