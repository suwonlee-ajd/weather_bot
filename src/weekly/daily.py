"""매일 특보 게시 — 평일 08:00·12:00, 앞서 올린 것에 없던 육상 특보의 종류·수준·시도가 걸렸을 때만.
풀리기만 했으면(전부든 일부든) 올리지 않고 기록만 맞춤(사용자 결정 — 해제 알림은 없음).
글은 weekly/warning_text — 주간 게시의 꼴(본문 두 문단 → «지금 기상특보» 문단 → 출처 줄).

    python -m src.weekly.daily              # 새로 걸렸으면 SLACK_WEATHER_CHANNEL(주간 게시와 같은 채널)에 게시
    python -m src.weekly.daily --dry-run    # 게시·기록 없이 올릴 글만 출력

월요일 아침은 돌지 않음(타이머) — 주간 게시(08:00)가 보낸 뒤 실은 특보를 같은 기록에 남겨 두어, 12:00 에는 그 뒤 새로
걸린 것만 올라감. 주간 게시가 특보를 싣지 못했으면(수집·전송 실패, 타이머 꺼짐) 12:00 에 평소처럼 올림.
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
from src.weekly.warning_text import STATE, daily_message, posted_key

log = logging.getLogger("warning-daily")


def compose(alerts: Iterable[warning.Alert], last: list[str],
            now: dt.datetime) -> tuple[str | None, list[str]] | None:
    """(올릴 글, 남길 열쇠). 종류·수준·시도가 앞서 올린 것(last)과 같으면 None.

    같은 시도 안에서 시군만 늘고 줄거나 예비특보 때만 바뀐 것은 올리지 않음(사용자 결정 — 거의 매일 올라가지 않게).
    풀리기만 했으면 글은 None 이고 열쇠만 — 풀렸던 특보가 다시 걸리면 새로 걸린 것으로 올라가게.
    """
    land = [a for a in alerts if a.kind not in warning.SEA_WARNINGS]
    key = posted_key(land)
    if key == last:
        return None
    return (daily_message(land, now) if set(key) - set(last) else None), key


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
        print(message or "새로 걸린 특보 없이 풀리기만 해 올리지 않음(기록만 맞춤)")
        return 0
    if message:
        try:
            send(channel, message, os.environ.get("SLACK_BOT_TOKEN", ""))
        except SlackApiError as exc:
            log.error("슬랙 전송 실패 — 채널 %s: %s", channel, exc.response.data)
            return 1
    if not store.save(STATE, {"key": key}):
        log.error("기록을 남기지 못했습니다 — 고치기 전까지 회차마다 같은 글이 다시 올라가거나 실패 알림이 감: %s", store.cache_dir())
        return 1
    if message:
        log.info("특보 게시 — %s", ", ".join(key))
    else:
        log.info("특보가 풀리기만 해 게시하지 않고 기록만 맞춥니다 — 남은 것: %s", ", ".join(key) or "없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
