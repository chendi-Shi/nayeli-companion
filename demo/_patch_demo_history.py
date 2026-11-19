import shutil
p = "/home/bysx/nayeli-demo/app.py"
shutil.copy(p, p + ".bak_pre_gate_history")
s = open(p, encoding="utf-8").read()
a = "hit = gate_mod.screen_input(last_user)"
b = "scanned = gate_mod.screen_output(text, last_user)"
assert s.count(a) == 1 and s.count(b) == 1, (s.count(a), s.count(b))
s = s.replace(a, "hit = gate_mod.screen_input(last_user, req.messages[:-1])")
s = s.replace(b, "scanned = gate_mod.screen_output(text, last_user, req.messages[:-1])")
open(p, "w", encoding="utf-8").write(s)
print("patched app.py")
