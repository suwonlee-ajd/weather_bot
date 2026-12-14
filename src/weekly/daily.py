"""매일 특보 게시 — 평일 08:00·12:00, 육상 특보의 종류·수준·시도가 앞서 올린 것과 다를 때만.
글은 weekly/warning_text — 주간 게시의 꼴(본문 두 문단 → «지금 기상특보» 문단 → 출처 줄).

    python -m src.weekly.daily              # 바뀌었으면 SLACK_WEATHER_CHANNEL(주간 게시와 같은 채널)에 게시
    python -m src.weekly.daily --dry-run    # 게시·기록 없이 올릴 글만 출력

월요일 아침(12시 전)은 주간 게시가 같은 문단을 실어 올리지 않고 기록만 함 — 12시에는 그 뒤 바뀐 것만 올라감.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
from collections.abc import Iterable

from slack_sdk.errors import SlackApiError

from src.common import store
from src.common.alert import send
from src.common.config import KST, weather_channel
from src.common.logsetup import setup
from src.kma import warning
from src.weekly.warning_text import daily_message

log = logging.getLogger("warning-daily")

STATE = "warning-daily"        # data/cache/warning-daily.json — 마지막으로 올린 특보의 종류·수준·시도


def compose(alerts: Iterable[warning.Alert], last: list[str], now: dt.datetime) -> tuple[str, list[str]] | None:
    """(올릴 글, 남길 열쇠). 종류·수준·시도가 앞서 올린 것(last)과 같으면 None.

    같은 시도 안에서 시군만 늘고 줄거나 예비특보 때만 바뀐 것은 올리지 않음(사용자 결정 — 거의 매일 올라가지 않게).
    모두 풀렸으면 해제 한 줄 — 앞서 올린 특보가 있을 때만.
    """
    land = [a for a in alerts if a.kind not in warning.SEA_WARNINGS]
    key = sorted({f"{a.kind} {a.level} {p}" for a in land for p in warning.provinces([a])})
    if key == last:
        return None
    return daily_message(land, now), key


def main(argv: list[str] | None = None, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="매일 특보 게시 (평일 08:00·12:00)")
    parser.add_argument("--dry-run", action="store_true", help="슬랙에 보내지 않고 기록도 남기지 않음")
    args = parser.parse_args(argv)
    setup("warning-daily")
    channel = weather_channel(required=False)
    if not channel and not args.dry_run:
        log.error("SLACK_WEATHER_CHANNEL 이 비어 있어 게시하지 않습니다 — .env 에 날씨 게시 채널 ID(C…)를 적으세요")
        return 1
    now = now or dt.datetime.now(tz=KST)
    try:
        alerts = warning.fetch()
    except warning.ERRORS as exc:
        log.error("특보를 받지 못해 게시하지 않습니다 — %s", exc)
        return 1
    saved = store.load(STATE)
    result = compose(alerts, saved.get("key", []) if isinstance(saved, dict) else [], now)
    if result is None:
        log.info("특보의 종류·수준·시도가 앞서 올린 것과 같아 게시하지 않습니다")
        return 0
    message, key = result
    if args.dry_run:
        print(message)
        return 0
    if now.weekday() == 0 and now.hour < 12:
        store.save(STATE, {"key": key})
        log.info("월요일 아침은 주간 게시가 특보를 실어 기록만 합니다")
        return 0
    try:
        send(channel, message, os.environ.get("SLACK_BOT_TOKEN", ""))
    except SlackApiError as exc:
        log.error("슬랙 전송 실패 — 채널 %s: %s", channel, exc.response.data)
        return 1
    store.save(STATE, {"key": key})
    log.info("특보 게시 — %s", ", ".join(key) or "해제")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
