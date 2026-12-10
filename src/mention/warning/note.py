"""날씨 답에 덧붙이는 특보 한 줄 — 그 구역에 지금 발효 중이거나 예고된 육상 특보가 있을 때만."""
from __future__ import annotations

import datetime as dt
import logging

from src.common.text import bold
from src.kma import warning
from src.kma.regions import Region, extract_region
from src.mention.texts import self_mention

log = logging.getLogger("weather-mention")


def _warning_note(where: Region | str, now: dt.datetime) -> list[str]:
    """where 는 광역 구역 또는 동네예보 이름(«서울특별시 강남구 역삼1동»).
    shortcut: 동네는 시도(첫 낱말)가 든 광역 구역의 특보로 답함 — 시군까지 거르려면 지역 칸의 시군을 읽어야 함.
    한 줄 때문에 날씨 답을 잃지 않게 어떤 실패든 빈 줄로."""
    try:
        return _note(where, now)
    except warning.ERRORS as exc:
        log.warning("특보 수집 실패 — 날씨만 답합니다: %s", exc)
    except Exception:
        log.warning("특보 한 줄 실패 — 날씨만 답합니다", exc_info=True)
    return []


def _note(where: Region | str, now: dt.datetime) -> list[str]:
    region = where if isinstance(where, Region) else extract_region(where.partition(" ")[0])[0]
    if region is None:
        return []
    region = warning.covered(region)
    at, alerts = warning.current(now, timeout=warning.NOTE_TIMEOUT_SEC)
    shown = warning.in_region([a for a in alerts if a.kind not in warning.SEA_WARNINGS], region.key)
    if not shown:
        return []
    names = (f"{a.kind} 예비특보 {warning.when_label(a.starts)}" if a.level == "예비" else bold(a.kind + a.level)
             for a in shown)
    return ["", f":warning: *지금 {region.label} 특보* — {' · '.join(dict.fromkeys(names))}",
            f"_{warning.SOURCE} · {warning.stamp(at)} · 지역까지 보려면 `{self_mention()} {region.key} 특보`_"]
