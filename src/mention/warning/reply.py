"""특보를 물었을 때의 단독 답 — 지금 발효 중인 특보·예비특보를 종류별로. 지역·종류를 말하면 그것만."""
from __future__ import annotations

import datetime as dt
import logging

import requests

from src.common.cache import get_or_set
from src.common.text import bold, short_date
from src.kma import warning
from src.kma.page import ScrapeError
from src.kma.regions import NATIONWIDE, REGIONS, Region, extract_region, region_by_key
from src.mention.parse import WARNING_RE, WEATHER_ASK_RE
from src.mention.reply import Reply
from src.mention.texts import self_mention

log = logging.getLogger("weather-mention")

CACHE_TTL_SEC = 300      # 특보는 수시로 바뀜 — 몰린 멘션만 한 번 받기로 묶음
ERRORS = (requests.RequestException, ScrapeError)


def warning_theme(query: str, now: dt.datetime) -> Reply | None:
    """특보 질문이면 답, 아니면 None."""
    if not WARNING_RE.search(query):
        return None
    region = _region(query)
    # 지역 날씨를 물으면 날씨 질문 ("대설특보라는데 강원 날씨")
    if WEATHER_ASK_RE.search(query) and region is not NATIONWIDE:
        return None
    try:
        alerts = get_or_set(("warning",), CACHE_TTL_SEC, warning.fetch, errors=ERRORS, error_ttl=60)
    except ERRORS as exc:
        log.warning("특보 수집 실패: %s", exc)
        return Reply("기상청 특보를 가져오지 못했습니다. 잠시 뒤 다시 불러 주세요.")
    kind = next((k for k in warning.KINDS if k in query), None)
    return Reply(_text(alerts, region, kind, now))


def _region(query: str) -> Region:
    region, _ = extract_region(query)
    if region is None:       # 구역 이름이 없으면 구역의 도시로 (수원 → 서울·인천·경기)
        flat = query.replace(" ", "")
        region = next((r for r in REGIONS[1:] if any(c in flat for c in r.cities)), NATIONWIDE)
    # shortcut: 영서·영동은 강원 전체 — warning.PROVINCES 참고
    return region_by_key("강원") if region.key in ("영서", "영동") else region


def _text(alerts: list[warning.Alert], region: Region, kind: str | None, now: dt.datetime) -> str:
    sea = kind in warning.SEA_WARNINGS
    place = NATIONWIDE if sea else region          # 바다 구역은 시도로 거를 수 없음
    picked = [a for a in alerts if (a.kind == kind if kind else a.kind not in warning.SEA_WARNINGS)]
    shown = warning.in_region(picked, place.key)
    what = f"{kind}특보" if kind else "기상특보"
    stamp = f"{short_date(now.date())} {now:%H:%M} 기준"

    if not shown:
        lines = [f"지금 *{place.label}* 에는 {what}가 없습니다 (예비특보 포함, {stamp})."]
    else:
        lines = [f":warning: *{place.label} {what}* ({stamp})"]
        for k, levels in warning.grouped(shown).items():
            lines.append(bold(k))
            lines += [f"• {level} — {' · '.join(regions)}" for level, regions in levels.items()]
    if sea and region is not NATIONWIDE:
        lines.append("_풍랑특보는 바다 구역이라 지역으로 거르지 않고 전국을 보여드립니다._")
    foot = warning.SOURCE
    if not kind and any(a.kind in warning.SEA_WARNINGS for a in alerts):
        foot += f" · 해상 풍랑특보는 빼고 보여드립니다 (`{self_mention()} 풍랑특보` 로 따로)"
    lines.append(f"_{foot}_")
    return "\n".join(lines)
