#!/bin/bash
# 매일 특보 게시 진입점 — 평일 08:00·12:00(월요일은 12:00 만) 한 번씩 돌고 끝남. weather-warning.timer 가 부름.
# .env 를 여기서 읽어 비밀값을 유닛 파일에 복사하지 않음.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# shellcheck source=deploy/_env.sh
. "$ROOT/deploy/_env.sh"
load_env "$ROOT/.env"

export TZ=Asia/Seoul
exec "$ROOT/.venv/bin/python" -m src.weekly.daily "$@"
