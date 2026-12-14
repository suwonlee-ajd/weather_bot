"""날씨 답에 덧붙이는 특보 한 줄 — 그 구역에 지금 발효 중이거나 예고된 육상 특보가 있을 때만."""
from __future__ import annotations

import datetime as dt
import logging
import re

from src.common.text import bold
from src.kma import warning
from src.kma.regions import Region, extract_region
from src.mention.texts import self_mention

log = logging.getLogger("weather-mention")


def _warning_note(where: Region | str, now: dt.datetime) -> list[str]:
    """where 는 광역 구역 또는 동네예보 이름(«서울특별시 강남구 역삼1동») — 동네는 그 시도(첫 낱말)의 특보만.
    한 줄 때문에 날씨 답을 잃지 않게 어떤 실패든 빈 줄로."""
    try:
        return _note(where, now)
    except warning.ERRORS as exc:
        log.warning("특보 수집 실패 — 날씨만 답합니다: %s", exc)
    except Exception:
        log.warning("특보 한 줄 실패 — 날씨만 답합니다", exc_info=True)
    return []


def _note(where: Region | str, now: dt.datetime) -> list[str]:
    if isinstance(where, Region):
        region = warning.covered(where)
    else:
        province = where.partition(" ")[0]
        region = extract_region(province)[0]       # 지역까지 보는 안내(`수도권 특보`)에 씀
        if region is None:
            return []
    at, alerts = warning.current(now, timeout=warning.NOTE_TIMEOUT_SEC)
    land = [a for a in alerts if a.kind not in warning.SEA_WARNINGS]
    if isinstance(where, Region):
        shown, label = warning.in_region(land, region.key), region.label
    else:
        shown = warning.in_province(land, province)
        # 이름은 특보의 시도로 — 광주는 특보에서 «전남광주통합시» 라 «광주광역시 특보» 로 쓰면 흑산도 특보가 광주 것처럼 읽힘
        label = "·".join(map(warning.short_province, warning.provinces(shown)))
    if not shown:
        return []
    return ["", f":warning: *지금 {label} 특보* — {_brief(shown)}",
            f"_{warning.SOURCE} · {warning.stamp(at)} · 지역까지 보려면 `{self_mention()} {region.key} 특보`_"]


def _brief(alerts: list[warning.Alert]) -> str:
    """발효 중인 종류·수준, 그다음 예비특보는 종류마다 예고된 때를 이른 순으로."""
    names = list(dict.fromkeys(bold(a.kind + a.level) for a in alerts if a.level != "예비"))
    ahead: dict[str, list[str]] = {}
    for a in sorted((a for a in alerts if a.level == "예비"), key=lambda a: _start(a.starts)):
        ahead.setdefault(a.kind, []).append(warning.when_label(a.starts))
    names += [f"{kind} 예비특보 {', '.join(dict.fromkeys(whens))}" for kind, whens in ahead.items()]
    return " · ".join(names)


def _start(text: str) -> tuple[str, int]:
    """«2026-12-09 오전(06~12시)» → («2026-12-09», 6). 오전·밤은 가나다로 세우면 순서가 틀림."""
    hour = re.search(r"\((\d+)", text)
    return text[:10], int(hour.group(1)) if hour else 0
