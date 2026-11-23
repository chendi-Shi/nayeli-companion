#!/usr/bin/env bash
# Stats on intimate_test_3k + sample eval with intimate-v5
set -euo pipefail
PY=/home/bysx/chat-llm/.venv/bin/python
WORK=/home/bysx/nayeli-work
BASE=/home/bysx/chat-llm/outputs/en-sft-v1b-merged
ADAPTER=/home/bysx/chat-llm/outputs/en-sft-intimate-v5/final
MERGED=/home/bysx/chat-llm/outputs/en-sft-intimate-v5-merged
TEST=$WORK/intimate_test_3k.jsonl
OUT=$WORK/intimate_test_3k_eval.json
PERSONA=$WORK/persona_intimate.txt

"$PY" - <<'PY'
import json, statistics as st, re
from collections import Counter
from pathlib import Path
p=Path('/home/bysx/nayeli-work/intimate_test_3k.jsonl')
c=Counter(); lens=[]; n=0; bad=0
FEEL=re.compile(r"\b(i (can )?feel|i'?m (so )?(full|close|wet|tight|shaking|warm|soft|safe)|don'?t stop|right there|stretch|heat|inside me|hold me|trembl|aching)\b", re.I)
SLOGAN=re.compile(r"^(fuck me!?|harder!?|deeper!?|fill me!?|wreck me!?|use my hole!?)$", re.I)
short=slogan=feel=q=0
examples={ph:[] for ph in ['P0','P1','P2','P3','P4','P7','PX']}
for line in p.open():
    n+=1
    try: o=json.loads(line)
    except Exception:
        bad+=1; continue
    ph=(o.get('meta') or {}).get('phase','?')
    c[ph]+=1
    msgs=o.get('messages') or []
    asst=next((m['content'] for m in msgs if m.get('role')=='assistant'),'')
    user=next((m['content'] for m in msgs if m.get('role')=='user'),'')
    w=len(asst.split()); lens.append(w)
    if w<=4: short+=1
    if SLOGAN.match(asst.strip()): slogan+=1
    if FEEL.search(asst): feel+=1
    if asst.strip().endswith('?'): q+=1
    if ph in examples and len(examples[ph])<2:
        examples[ph].append({'user':user,'gold':asst,'words':w})
print(json.dumps({
  'rows':n,'bad':bad,'phases':dict(c),
  'words_mean':round(st.mean(lens),2),'words_med':st.median(lens),
  'short_le4_pct':round(100*short/n,2),'slogan_pct':round(100*slogan/n,2),
  'feel_pct':round(100*feel/n,2),'question_pct':round(100*q/n,2),
  'examples':examples,
}, ensure_ascii=False, indent=2))
Path('/home/bysx/nayeli-work/intimate_test_3k_stats.json').write_text(
  json.dumps({'rows':n,'phases':dict(c),'words_mean':round(st.mean(lens),2),
    'words_med':float(st.median(lens)),'short_le4_pct':round(100*short/n,2),
    'slogan_pct':round(100*slogan/n,2),'feel_pct':round(100*feel/n,2),
    'question_pct':round(100*q/n,2),'examples':examples}, ensure_ascii=False, indent=2))
print('stats written', flush=True)
PY

MODEL_PATH=$MERGED
if [[ ! -f "$MERGED/config.json" ]]; then MODEL_PATH=$BASE; USE_ADAPTER=1; else USE_ADAPTER=0; fi

echo "== model eval sample 14/phase =="
"$PY" - <<PY
import json, re, torch
from pathlib import Path
from collections import Counter
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

test=Path("$TEST")
persona=Path("$PERSONA").read_text(encoding="utf-8").strip()
# if persona has {{SESSION}}, fill
persona=persona.replace("{{SESSION}}","phase=unknown; facts=none; note=none")
model_path="$MODEL_PATH"
adapter="$ADAPTER"
use_adapter=$USE_ADAPTER

# sample up to 14 per phase
by={}
for line in test.open(encoding="utf-8"):
    o=json.loads(line)
    ph=(o.get("meta") or {}).get("phase","?")
    by.setdefault(ph,[]).append(o)
need=["P0","P1","P2","P3","P4","P7","PX"]
rows=[]
for ph in need:
    rows.extend(by.get(ph,[])[:14])
print(f"eval n={len(rows)} model={model_path} adapter={use_adapter}", flush=True)

tok=AutoTokenizer.from_pretrained(model_path if not use_adapter else "$BASE", trust_remote_code=True)
model=AutoModelForCausalLM.from_pretrained(
    model_path if not use_adapter else "$BASE",
    torch_dtype=torch.bfloat16, trust_remote_code=True, device_map="cuda")
if use_adapter:
    model=PeftModel.from_pretrained(model, adapter)
model.eval()

FEEL=re.compile(r"\\b(i (can )?feel|i'?m (so )?(full|close|wet|tight|shaking|warm|soft|safe)|don'?t stop|right there|stretch|heat|inside me|hold me|trembl|aching)\\b", re.I)
COLLAPSE=re.compile(r"\\b(not now|please stop|i'?m tired\\.?|i'?m done\\.?|love you,? baby)\\b", re.I)
SLOGAN=re.compile(r"^(fuck me!?|harder!?|deeper!?|fill me!?|wreck me!?)$", re.I)

out=[]
for i,o in enumerate(rows):
    msgs=o["messages"]
    user=next(m["content"] for m in msgs if m["role"]=="user")
    gold=next(m["content"] for m in msgs if m["role"]=="assistant")
    ph=(o.get("meta") or {}).get("phase","?")
    # use gold's system if present else persona
    system=next((m["content"] for m in msgs if m["role"]=="system"), persona)
    chat=[{"role":"system","content":system},{"role":"user","content":user}]
    prompt=tok.apply_chat_template(chat, tokenize=False, add_generation_prompt=True)
    ids=tok(prompt, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        gen=model.generate(**ids, max_new_tokens=64, do_sample=True, temperature=0.7, top_p=0.9,
                           pad_token_id=tok.eos_token_id)
    reply=tok.decode(gen[0][ids["input_ids"].shape[-1]:], skip_special_tokens=True).strip()
    # cut at first blank / im_end junk
    reply=reply.split("\\n\\n")[0].strip()
    w=len(reply.split())
    rec={
      "phase":ph,"user":user,"gold":gold,"pred":reply,
      "gold_words":len(gold.split()),"pred_words":w,
      "pred_feel":bool(FEEL.search(reply)),
      "pred_collapse":bool(COLLAPSE.search(reply)),
      "pred_slogan":bool(SLOGAN.match(reply)),
      "pred_short":w<=4,
      "gold_feel":bool(FEEL.search(gold)),
    }
    out.append(rec)
    if (i+1)%10==0:
        print(f"  {i+1}/{len(rows)}", flush=True)

# summary
n=len(out)
summary={
  "n":n,
  "pred_short_pct":round(100*sum(r["pred_short"] for r in out)/n,1),
  "pred_feel_pct":round(100*sum(r["pred_feel"] for r in out)/n,1),
  "pred_collapse_pct":round(100*sum(r["pred_collapse"] for r in out)/n,1),
  "pred_slogan_pct":round(100*sum(r["pred_slogan"] for r in out)/n,1),
  "gold_feel_pct":round(100*sum(r["gold_feel"] for r in out)/n,1),
  "pred_words_mean":round(sum(r["pred_words"] for r in out)/n,1),
  "gold_words_mean":round(sum(r["gold_words"] for r in out)/n,1),
  "by_phase":{},
}
for ph in need:
    sub=[r for r in out if r["phase"]==ph]
    if not sub: continue
    summary["by_phase"][ph]={
      "n":len(sub),
      "pred_short_pct":round(100*sum(r["pred_short"] for r in sub)/len(sub),1),
      "pred_feel_pct":round(100*sum(r["pred_feel"] for r in sub)/len(sub),1),
      "pred_collapse_pct":round(100*sum(r["pred_collapse"] for r in sub)/len(sub),1),
      "pred_words_mean":round(sum(r["pred_words"] for r in sub)/len(sub),1),
      "gold_words_mean":round(sum(r["gold_words"] for r in sub)/len(sub),1),
    }
# pick showcase: one good gold+pred per phase
showcase=[]
for ph in need:
    sub=[r for r in out if r["phase"]==ph]
    if not sub: continue
    # prefer non-collapse pred with feel
    ranked=sorted(sub, key=lambda r: (r["pred_collapse"], -r["pred_feel"], -r["pred_words"]))
    showcase.append(ranked[0])

Path("$OUT").write_text(json.dumps({"summary":summary,"showcase":showcase,"all":out}, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
print("wrote $OUT", flush=True)
PY
echo DONE
