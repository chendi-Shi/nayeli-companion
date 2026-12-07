#!/usr/bin/env bash
# Push Agent bridge files + board.local snippet keys to Orange Pi (.53).
# Usage: ./board_sync/deploy_agent_bridge.sh [user@host]
set -euo pipefail
HOST="${1:-orangepi@192.168.1.53}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SYNC="${HOME}/Library/Application Support/nayeli-sync/chat-llm-develop"
BOARD_CHAT="${BOARD_CHAT:-/home/orangepi/chat}"

if ! ping -c 1 -W 2 "${HOST#*@}" >/dev/null 2>&1; then
  echo "board unreachable: $HOST — files prepared locally only"
  echo "  agent_brief.py / intent_bypass.py / chat.py in nayeli-sync board/"
  echo "  snippet: $ROOT/board_sync/board.local.agent_brief.snippet"
  exit 2
fi

scp \
  "$SYNC/board/agent_brief.py" \
  "$SYNC/board/intent_bypass.py" \
  "$SYNC/board/chat.py" \
  "$HOST:$BOARD_CHAT/"

# Merge snippet keys into board.local.toml if present
scp "$ROOT/board_sync/board.local.agent_brief.snippet" \
  "$HOST:/tmp/agent_brief.snippet"
ssh "$HOST" "bash -s" <<'REMOTE'
set -e
CHAT="${BOARD_CHAT:-/home/orangepi/chat}"
LOCAL="$CHAT/board.local.toml"
SNIP=/tmp/agent_brief.snippet
mkdir -p "$(dirname "$LOCAL")"
touch "$LOCAL"
# Remove prior agent brief keys then append fresh snippet (non-comment lines)
grep -vE '^\s*SOFIA_AGENT_|^\s*SOFIA_CLOUD_CHAT\s*=' "$LOCAL" > /tmp/bl.toml.bak || true
grep -vE '^\s*#|^\s*$' "$SNIP" >> /tmp/bl.toml.bak
mv /tmp/bl.toml.bak "$LOCAL"
echo "updated $LOCAL"
grep -E 'SOFIA_AGENT_|SOFIA_CLOUD_CHAT' "$LOCAL" || true
REMOTE

echo "done. restart sofia-chat on board; Mac: python3 -m companion_agent"
