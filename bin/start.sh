#!/bin/bash
# 날씨 봇을 켬 — 멘션 봇(상시)과 타이머(주간 게시 · 매일 특보 · 정리).
#
#   bin/start.sh              전부
#   bin/start.sh mention      멘션 봇만
#   bin/start.sh timers       타이머만
#   bin/start.sh -r           떠 있는 멘션 봇도 다시 띄움 — 코드 갱신 후 반영
#
# systemd 유닛이 등록된 서버(deploy/DEPLOY.md §3)는 유닛을 켬.
# 유닛이 없으면 멘션 봇만 백그라운드로 띄움 — 죽어도 되살리지 않고 타이머도 없음.
# disable 해 둔 타이머는 켜지 않음 — GitHub Actions 가 주간 게시를 맡는 서버에서
# weather-weekly.timer 까지 켜면 같은 주에 두 번 올라감(deploy/DEPLOY.md §4).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=bin/_service.sh
. "$ROOT/bin/_service.sh"

restart=false
target=all
for arg in "$@"; do
  case "$arg" in
    -r|--restart) restart=true ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) target="$arg" ;;
  esac
done

detect_mode
units_for "$target"

stray=$(stray_mentions)
if [[ -n "$stray" ]]; then
  echo "경고: 이 스크립트 밖에서 띄운 멘션 봇이 있습니다 (PID $(echo $stray)). 한 멘션에 두 번 답하게 되니 먼저 끄세요." >&2
fi

if [[ "$MODE" == direct ]]; then
  wants_mention && direct_start
  show_status
  exit 0
fi

for unit in "${UNITS[@]}"; do
  if [[ "$unit" == *.timer ]] && ! "${SCTL[@]}" is-enabled --quiet "$unit"; then
    echo "  $unit — disable 상태라 켜지 않습니다"
    continue
  fi
  # 재시작 한도에 걸려 멈춘 멘션 봇도 다시 띄울 수 있게
  [[ "$unit" == *.service ]] && "${SCTL[@]}" reset-failed "$unit" 2>/dev/null || true
  if $restart && [[ "$unit" == *.service ]]; then
    "${SCTL[@]}" restart "$unit"
    echo "  $unit — 다시 띄움"
  else
    "${SCTL[@]}" start "$unit"
    echo "  $unit — 켬"
  fi
done

# 뜨자마자 죽는 경우(.env 누락·venv 경로)를 잡으려 잠깐 지켜봄
if wants_mention; then
  sleep 3
  if ! "${SCTL[@]}" is-active --quiet "$MENTION_UNIT"; then
    echo "멘션 봇이 떠 있지 않습니다. 최근 기록:" >&2
    "${JCTL[@]}" -u "$MENTION_UNIT" -n 20 --no-pager >&2 || true
    exit 1
  fi
fi

show_status
