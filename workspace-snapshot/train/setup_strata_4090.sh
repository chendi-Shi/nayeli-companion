#!/usr/bin/env bash
# Install + launch Strata on the 4090 host for corpus generation.
# Specs assumed: RTX 4090 24GB, ~64GB RAM, NVMe with >=120GB free.
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
export STRATA_SOURCE="${STRATA_SOURCE:-modelscope}"

# Prefer IQ3_XXS (quality). Fall back to Q2_0 if plan says RAM is too tight.
FAMILY="${FAMILY:-qwen}"
MODEL="${MODEL:-IQ3_XXS}"
CONTEXT="${CONTEXT:-32k}"
API_KEY="${API_KEY:-$(openssl rand -hex 24)}"
DATA_DIR="${DATA_DIR:-${HOME}/.local/share/strata}"

say() { printf '[strata-4090] %s\n' "$*"; }

if ! command -v strata >/dev/null 2>&1; then
  say "strata CLI missing; run local-feed install first (see comments below)"
  exit 1
fi

say "version: $(strata --version)"
say "planning ${FAMILY}/${MODEL} context=${CONTEXT} source=${STRATA_SOURCE}"
strata launch --family "$FAMILY" --model "$MODEL" --context "$CONTEXT" \
  --vision off --plan --output json | tee /tmp/strata_plan.json

say "launching (downloads via ModelScope; first run may take 30-90 min)"
nohup env STRATA_SOURCE="$STRATA_SOURCE" \
  strata launch --family "$FAMILY" --model "$MODEL" --context "$CONTEXT" \
  --vision off --api-key "$API_KEY" --yes --no-tui \
  >"${HOME}/strata_launch.log" 2>&1 &
echo $! >"${HOME}/strata_launch.pid"
say "pid=$(cat "${HOME}/strata_launch.pid") log=${HOME}/strata_launch.log key=${API_KEY}"

# Local-feed install (when GitHub is slow):
#   On a machine that can download:
#     curl -L -o strata-control-….tar.gz <release-url>
#     also fetch install.sh + install-manifest.txt (+ feed.json if required)
#   Then on 4090:
#     python3 -m http.server 8099 --directory /path/to/feed
#     STRATA_FEED=http://127.0.0.1:8099 sh install.sh
