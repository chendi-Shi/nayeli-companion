#!/usr/bin/env bash
echo '=== strata roots ==='
ls -lah /home/bysx/.local/share/strata 2>/dev/null | head
echo '=== models ==='
du -sh /home/bysx/.local/share/strata/Strata-data/models/* 2>/dev/null | sort -h
echo '=== packs ==='
ls -lah /home/bysx/.local/share/strata/Strata-data/packs 2>/dev/null
find /home/bysx/.local/share/strata/Strata-data/packs -maxdepth 2 -type f 2>/dev/null | head -40
echo '=== name hits ==='
find /home/bysx/.local/share/strata -iname '*125*' -o -iname '*235*' -o -iname '*qwen*' -o -iname '*IQ3*' 2>/dev/null | head -60
echo '=== launch configs ==='
ls -lah /home/bysx/.local/state/strata/launch 2>/dev/null
for f in /home/bysx/.local/state/strata/launch/*.json; do
  [[ -f "$f" ]] || continue
  echo "-- $f"
  python3 -c "import json;d=json.load(open('$f'));print({k:d.get(k) for k in d if k in ('model','pack','name','id','native','path','gguf') or 'model' in k.lower() or 'pack' in k.lower()});print(list(d)[:30])" 2>/dev/null || head -c 500 "$f"; echo
done
echo '=== recent strata serve cmdline ==='
ps aux | grep -i strata | grep -v grep | head -5 || true
# from earlier logs: IQ3_XXS Qwen3.8-Flash
ls -lah /home/bysx/.local/share/strata/Strata-data/models/IQ3_XXS 2>/dev/null | head
du -sh /home/bysx/.local/share/strata/Strata-data/models/IQ3_XXS/* 2>/dev/null
