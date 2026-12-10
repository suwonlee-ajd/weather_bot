"""특보를 물었을 때의 단독 답 — 지금 발효 중인 특보·예비특보를 종류별로. 지역·종류를 말하면 그것만."""
from __future__ import annotations

import datetime as dt
import logging
import re

from src.common.text import bold, short_date
from src.kma import warning
from src.kma.regions import NATIONWIDE, REGIONS, Region, extract_region, region_by_key
from src.mention.parse import OTHER_ALERT_RE, WARNING_RE, WEATHER_ASK_RE
from src.mention.reply import Reply
from src.mention.texts import NO_EMOJI, self_mention

log = logging.getLogger("weather-mention")

_KIND_RE = re.compile("|".join(warning.KINDS))


def warning_theme(query: str, now: dt.datetime) -> Reply | None:
    """특보 질문이면 답, 아니면 None."""
    if not WARNING_RE.search(query):
        return None
    asked = sorted((k for k in warning.KINDS if k in query), key=query.index)    # 물은 순서대로
    if OTHER_ALERT_RE.search(query) and not asked:
        return Reply("미세먼지·오존 경보(에어코리아)나 산불 경보(산림청)는 기상청 특보가 아니라 "
                     f"제가 볼 수 없습니다. {NO_EMOJI}")
    region = _region(query)
    # 지역 날씨를 물으면 날씨 질문 ("대설특보라는데 강원 날씨")
    if WEATHER_ASK_RE.search(query) and region is not NATIONWIDE:
        return None
    try:
        at, alerts = warning.current(now)
    except warning.ERRORS as exc:
        log.warning("특보 수집 실패: %s", exc)
        return Reply("기상청 특보를 가져오지 못했습니다. 잠시 뒤 다시 불러 주세요.")
    return Reply(_text(alerts, region, asked, at))


def _region(query: str) -> Region:
    # 특보 낱말을 지우고 찾음 — «한파주의보» 의 «파주» 를 도시로 읽지 않게
    bare = WARNING_RE.sub(" ", _KIND_RE.sub(" ", query))
    region, _ = extract_region(bare)
    if region is None:       # 구역 이름이 없으면 구역의 도시로 (수원 → 서울·인천·경기)
        flat = bare.replace(" ", "")
        region = next((r for r in REGIONS[1:] if any(c in flat for c in r.cities)), NATIONWIDE)
    # 영서·영동을 물어도 강원 전체 특보를 보여주므로(kma/warning shortcut) 제목도 강원으로
    return region_by_key("강원") if region.key in ("영서", "영동") else region


def _text(alerts: list[warning.Alert], region: Region, asked: list[str], at: dt.datetime) -> str:
    sea = [k for k in asked if k in warning.SEA_WARNINGS]
    picked = [a for a in alerts if (a.kind in asked if asked else a.kind not in warning.SEA_WARNINGS)]
    # 바다 구역은 시도로 거를 수 없어 그대로 둠
    shown = (warning.in_region([a for a in picked if a.kind not in sea], region.key)
             + [a for a in picked if a.kind in sea])
    place = NATIONWIDE if asked and len(sea) == len(asked) else region
    what = f"{'·'.join(asked)}특보" if asked else "기상특보"
    stamp = f"{short_date(at.date())} {at:%H:%M} 기준"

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
    if not asked and place is NATIONWIDE and any(a.kind in warning.SEA_WARNINGS for a in alerts):
        foot += f" · 해상 풍랑특보는 빼고 보여드립니다 (`{self_mention()} 풍랑특보` 로 따로)"
    lines.append(f"_{foot}_")
    return "\n".join(lines)
