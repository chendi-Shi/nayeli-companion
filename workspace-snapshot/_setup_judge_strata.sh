#!/usr/bin/env bash
# Deploy judge code + Strata judge endpoint + self-check
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
export PYTHONUNBUFFERED=1
AL=/home/bysx/agentloom
PY="$AL/.venv/bin/python"
API_KEY="${STRATA_API_KEY:-nayeli-gen-local}"
LOG=/home/bysx/nayeli-work/setup_judge_strata.log
exec > >(tee -a "$LOG") 2>&1
say() { printf '[judge-setup] %s\n' "$*"; }

cd "$AL"

say "1) deploy three files from Mac :8899"
for f in src/agentloom/evaluators.py src/agentloom/cli.py src/agentloom/server.py; do
  curl -fsS "http://192.168.1.34:8899/$f" -o "$f.new"
  mv "$f.new" "$f"
  echo "updated $f ($(wc -c < "$f") bytes)"
done

say "2) write judge config"
JUDGE_BLOCK='
AGENTLOOM_JUDGE_ENDPOINT=http://127.0.0.1:8080/v1
AGENTLOOM_JUDGE_MODEL=qwen3.8-flash-next-iq3_xxs
AGENTLOOM_JUDGE_API_KEY=nayeli-gen-local
AGENTLOOM_JUDGE_TIMEOUT=90
'
# user-readable env (used by our scripts)
touch /home/bysx/.agentloom.env
if ! grep -q 'AGENTLOOM_JUDGE_ENDPOINT' /home/bysx/.agentloom.env 2>/dev/null; then
  printf '%s\n' "$JUDGE_BLOCK" >> /home/bysx/.agentloom.env
  echo "appended ~/.agentloom.env"
else
  # update in place
  python3 - <<'PY'
from pathlib import Path
p=Path('/home/bysx/.agentloom.env')
lines=p.read_text().splitlines()
keys={
 'AGENTLOOM_JUDGE_ENDPOINT':'http://127.0.0.1:8080/v1',
 'AGENTLOOM_JUDGE_MODEL':'qwen3.8-flash-next-iq3_xxs',
 'AGENTLOOM_JUDGE_API_KEY':'nayeli-gen-local',
 'AGENTLOOM_JUDGE_TIMEOUT':'90',
}
out=[]; seen=set()
for line in lines:
  if '=' in line and not line.strip().startswith('#'):
    k=line.split('=',1)[0].strip()
    if k in keys:
      out.append(f'{k}={keys[k]}'); seen.add(k); continue
  out.append(line)
for k,v in keys.items():
  if k not in seen: out.append(f'{k}={v}')
p.write_text('\n'.join(out)+'\n')
print('updated ~/.agentloom.env')
PY
fi
# system env if writable
if [[ -w /etc/agentloom/agentloom.env ]] 2>/dev/null; then
  if ! grep -q 'AGENTLOOM_JUDGE_ENDPOINT' /etc/agentloom/agentloom.env; then
    printf '%s\n' "$JUDGE_BLOCK" >> /etc/agentloom/agentloom.env
  fi
elif sudo -n true 2>/dev/null; then
  sudo mkdir -p /etc/agentloom
  if [[ ! -f /etc/agentloom/agentloom.env ]] || ! sudo grep -q 'AGENTLOOM_JUDGE_ENDPOINT' /etc/agentloom/agentloom.env; then
    printf '%s\n' "$JUDGE_BLOCK" | sudo tee -a /etc/agentloom/agentloom.env >/dev/null
  fi
else
  echo "skip /etc/agentloom (no passwordless sudo); using ~/.agentloom.env"
fi

say "3) free GPU + start Strata on :8080"
pkill -f '/home/bysx/nayeli-demo/app.py' 2>/dev/null || true
[[ -f /home/bysx/nayeli-demo/demo.pid ]] && kill "$(cat /home/bysx/nayeli-demo/demo.pid)" 2>/dev/null || true
sleep 2
strata launch --stop 2>/dev/null || true
sleep 2
pkill -9 -f 'components/engine/.*/strata ' 2>/dev/null || true
sleep 2
nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader || true

nohup env STRATA_SOURCE="${STRATA_SOURCE:-modelscope}" \
  strata launch --family qwen --model IQ3_XXS --context 32k \
  --vision off --drafting off --api-key "$API_KEY" --yes --no-tui \
  >/home/bysx/strata_launch.log 2>&1 &
echo $! >/home/bysx/strata_launch.pid
say "strata launching pid=$(cat /home/bysx/strata_launch.pid)"

for i in $(seq 1 60); do
  if curl -sf -m 2 -H "Authorization: Bearer ${API_KEY}" \
       http://127.0.0.1:8080/v1/models >/tmp/strata_models.json 2>/dev/null; then
    say "strata up after ~$((i*5))s"
    break
  fi
  if curl -sf -m 2 http://127.0.0.1:8080/v1/models >/tmp/strata_models.json 2>/dev/null; then
    say "strata up (no auth) after ~$((i*5))s"
    break
  fi
  sleep 5
  if [[ $i -eq 60 ]]; then
    say "FAIL strata not up"; tail -50 /home/bysx/strata_launch.log; exit 1
  fi
done
python3 -c 'import json;d=json.load(open("/tmp/strata_models.json"));print("models",[x["id"] for x in d.get("data",[])])'
ss -lntp | grep 8080 || true

say "4) restart agentloom serve"
if systemctl list-unit-files 2>/dev/null | grep -q '^agentloom'; then
  sudo -n systemctl restart agentloom 2>/dev/null || sudo systemctl restart agentloom || true
else
  # kill old serve on 8770 and restart with env
  pkill -f 'agentloom serve --host 127.0.0.1 --port 8770' 2>/dev/null || true
  sleep 1
  set -a
  # shellcheck disable=SC1091
  . /home/bysx/.agentloom.env
  set +a
  nohup "$PY" -m agentloom serve --host 127.0.0.1 --port 8770 \
    >/home/bysx/agentloom_serve_8770.log 2>&1 &
  echo $! >/home/bysx/agentloom_serve_8770.pid
  say "agentloom serve pid=$(cat /home/bysx/agentloom_serve_8770.pid)"
fi
sleep 2

say "5) judge check"
cd "$AL"
export PYTHONPATH=src
set -a; . /home/bysx/.agentloom.env; set +a
"$PY" -m agentloom judge check \
  --endpoint http://127.0.0.1:8080/v1 \
  --model qwen3.8-flash-next-iq3_xxs \
  --api-key nayeli-gen-local
echo
say "done"
