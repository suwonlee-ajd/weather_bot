#!/bin/bash
# 날씨 봇을 끔.
#
#   bin/stop.sh               전부 — 멘션 봇과 타이머(주간 게시 · 매일 특보 · 정리)
#   bin/stop.sh mention       멘션 봇만
#   bin/stop.sh timers        타이머만 — 이번 주 게시를 건너뛸 때(매일 특보도 멈춤)
#
# systemd 유닛이 있으면 유닛을, 없으면 bin/start.sh 가 직접 띄운 봇을 끔.
# 끄기만 하고 disable 하지 않음 — 재부팅하면 enable 된 유닛은 다시 켜짐.
# 아예 끄려면: systemctl --user disable --now <유닛>  (root 서버는 sudo systemctl)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=bin/_service.sh
. "$ROOT/bin/_service.sh"

target=all
for arg in "$@"; do
  case "$arg" in
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) target="$arg" ;;
  esac
done

detect_mode
units_for "$target"

if [[ "$MODE" == direct ]]; then
  wants_mention && direct_stop
else
  for unit in "${UNITS[@]}"; do
    # 새 유닛을 아직 복사하지 않은 서버 — stop 이 실패해 나머지를 끄지 못하는 일이 없게
    "${SCTL[@]}" cat "$unit" >/dev/null 2>&1 || { echo "  $unit — 등록되지 않음"; continue; }
    "${SCTL[@]}" stop "$unit"
    echo "  $unit — 끔"
  done
fi

stray=$(stray_mentions)
if [[ -n "$stray" ]] && wants_mention; then
  echo "참고: 이 스크립트 밖에서 띄운 멘션 봇이 아직 떠 있습니다 (PID $(echo $stray)). 그대로 둡니다." >&2
fi

show_status
