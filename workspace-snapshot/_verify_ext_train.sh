#!/usr/bin/env bash
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /home/bysx/.agentloom.env
set +a
export PYTHONPATH=/home/bysx/agentloom/src
AL=/home/bysx/agentloom/.venv/bin/agentloom

echo "AGENTLOOM_DB=${AGENTLOOM_DB:0:40}..."
"$AL" --version
/home/bysx/agentloom/.venv/bin/python - <<'PY'
from agentloom.training import jobs
assert hasattr(jobs, "register_external_job")
assert hasattr(jobs, "finish_external_job")
print("import ok")
PY

mkdir -p /tmp/fake-adapter-intimate
printf '%s\n' '{"base_model_name_or_path":"fake"}' > /tmp/fake-adapter-intimate/adapter_config.json
printf 'FAKEADAPTERBYTES1234567890\n' > /tmp/fake-adapter-intimate/adapter_model.safetensors

NAME="intimate-lora-fake-$(date +%F-%H%M%S)"
JOB=$("$AL" train register \
  --name "$NAME" \
  --base-model /data/models/Qwen2.5-1.5B-Instruct \
  --datasets bfcl-simple-python \
  --note "fake adapter verify")
echo "REGISTERED=$JOB"

"$AL" train jobs --limit 5

"$AL" train finish \
  --id "$JOB" \
  --adapter-dir /tmp/fake-adapter-intimate \
  --steps 120 \
  --loss 0.031 \
  --train-samples 100 \
  --note "fake verify"

"$AL" train jobs --limit 5
"$AL" checkpoints 2>&1 | head -20

# API finish route: restart service so server picks up code
if command -v systemctl >/dev/null 2>&1; then
  echo "(restart agentloom for API finish route — needs sudo; skip if denied)"
  sudo -n systemctl restart agentloom 2>/dev/null && sleep 2 && systemctl is-active agentloom || echo "skip restart (no sudo -n)"
fi
echo VERIFY_OK
