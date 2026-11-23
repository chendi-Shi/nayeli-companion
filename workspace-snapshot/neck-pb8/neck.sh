#!/bin/zsh
# 脖子控制的小封装，省得手打 URL。
#
#   ./neck.sh state          看当前状态
#   ./neck.sh pos 1200       转到 1200 µs 并停住
#   ./neck.sh sweep          来回摆
#   ./neck.sh hold           停在当前位置
#   ./neck.sh center         回中（1500 µs）
#
# 位置范围 500–2500 µs，1500 是中位。

set -e
BASE="http://127.0.0.1:8911"

case "$1" in
  state)
    curl -s "$BASE/state"; echo ;;
  pos)
    [ -z "$2" ] && { echo "用法: ./neck.sh pos <500-2500>"; exit 1; }
    curl -s -X POST "$BASE/set?pos=$2&mode=0"; echo ;;
  sweep)
    curl -s -X POST "$BASE/set?pos=1500&mode=1"; echo ;;
  hold)
    curl -s -X POST "$BASE/set?pos=1500&mode=0"; echo ;;
  center)
    curl -s -X POST "$BASE/set?pos=1500&mode=0"; echo ;;
  *)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
