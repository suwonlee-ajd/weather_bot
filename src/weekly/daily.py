"""매일 특보 게시 — 육상 주의보·경보의 종류·수준·시도가 새로 걸렸을 때만(compose). 해제·예비특보만으로는 올리지 않음(사용자 결정).
글은 weekly/warning_text — 주간 게시의 꼴(본문 두 문단 → «지금 기상특보» 문단 → 출처 줄).

    python -m src.weekly.daily              # 새로 걸렸으면 SLACK_WEATHER_CHANNEL(주간 게시와 같은 채널)에 게시
    python -m src.weekly.daily --dry-run    # 게시·기록 없이 올릴 글만 출력

월요일은 돌지 않음(타이머) — 주간 게시가 실은 특보를 같은 기록에 남겨 두어 화요일엔 그 뒤 새로 걸린 것만.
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


def compose(alerts: Iterable[warning.Alert], last: list[str], now: dt.datetime) -> tuple[str | None, list[str]]:
    """(올릴 글, 남길 열쇠). 앞서 올린 것(last)에 없던 주의보·경보의 종류·수준·시도가 있을 때만 글.

    같은 시도 안에서 시군만 늘고 줄거나 예비특보 때만 바뀐 것은 올리지 않음(사용자 결정 — 거의 매일 올라가지 않게).
    예비특보만 새로 나왔거나 풀리기만 했으면 글은 None 이고 열쇠만 — 주의보·경보가 새로 걸리면 그때 올라감(글엔 예비특보도).
    """
    land = [a for a in alerts if a.kind not in warning.SEA_WARNINGS]
    issued = posted_key(a for a in land if a.level != "예비")
    return (daily_message(land, now) if set(issued) - set(last) else None), posted_key(land)


def main(argv: list[str] | None = None, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="매일 특보 게시")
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
    last = saved.get("key") if isinstance(saved, dict) else None
    message, key = compose(alerts, last if isinstance(last, list) else [], now)   # 망가진 기록은 없던 것으로
    if key == last:
        log.info("특보의 종류·수준·시도가 앞서 올린 것과 같아 게시하지 않습니다")
        return 0
    if args.dry_run:
        print(message or "새로 걸린 주의보·경보가 없어 올리지 않음(기록만 맞춤)")
        return 0
    if message:
        try:
            send(channel, message, os.environ.get("SLACK_BOT_TOKEN", ""))
        except SlackApiError as exc:
            log.error("슬랙 전송 실패 — 채널 %s: %s", channel, exc.response.data)
            return 1
    if not store.save(STATE, {"key": key}):
        log.error("기록을 남기지 못했습니다 — %s", store.cache_dir())
        return 1
    if message:
        log.info("특보 게시 — %s", ", ".join(key))
    else:
        log.info("새로 걸린 주의보·경보가 없어 게시하지 않고 기록만 맞춥니다 — 지금: %s", ", ".join(key) or "없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
