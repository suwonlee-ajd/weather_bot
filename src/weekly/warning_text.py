"""특보 글 — 주간 게시의 «지금 기상특보» 문단, 매일 특보 게시의 본문(지금 특보 · 권하는 말)과 해제 한 줄,
둘이 같이 쓰는 게시 기록(무엇을 올렸나). 언제 올릴지(앞서 올린 것과 견주기)는 weekly/daily."""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Iterable

from src.advice.phrases import WARNING_TIPS
from src.common.text import bold
from src.kma import warning
from src.weekly.body import THEME_SENTENCES
from src.weekly.paragraph import Block, Message, Paragraph

log = logging.getLogger(__name__)

LIFTED = ":white_check_mark: *기상특보 해제* — 앞서 알린 육상 특보가 지금은 모두 풀렸습니다"
CLOSING = "출퇴근길 안전에 유의하시기 바랍니다."
RANK = {level: i for i, level in enumerate(("예비", "주의보", "경보", "중대경보"))}
STATE = "warning-daily"        # data/cache/warning-daily.json — 마지막으로 올린 특보의 종류·수준·시도(주간·매일 게시가 남김)


def posted_key(alerts: Iterable[warning.Alert]) -> list[str]:
    """게시 기록의 열쇠 — 육상 특보의 «종류 수준 시도». 같은 시도 안의 시군·예비특보 때는 넣지 않음(사용자 결정)."""
    land = [a for a in alerts if a.kind not in warning.SEA_WARNINGS]
    return sorted({f"{a.kind} {a.level} {p}" for a in land for p in warning.provinces([a])})


def warning_paragraph(alerts: Iterable[warning.Alert]) -> Paragraph | None:
    """«지금 기상특보» 문단 — 육상 특보만 종류별로. 없으면 None."""
    kinds = warning.grouped(a for a in alerts if a.kind not in warning.SEA_WARNINGS)
    if not kinds:
        return None
    paragraph = Paragraph("지금 기상특보", emoji=":warning:")
    for kind, levels in kinds.items():
        paragraph.line(bold(kind))
        for level, regions in levels.items():
            paragraph.add(level, " · ".join(regions))
    return paragraph


def daily_message(land: list[warning.Alert], now: dt.datetime) -> str:
    """매일 특보 게시 글 — 주간 게시의 꼴(본문 두 문단 → 특보 문단 → 출처 줄). 모두 풀렸으면 해제 한 줄."""
    credit = f"특보 · {warning.SOURCE} ({warning.stamp(now)})"
    paragraph = warning_paragraph(land)
    if paragraph is None:
        return f"{LIFTED}\n\n_{credit}_"
    return Message(f"{_lead(land)}\n\n{_tips(land)}").add(Block(paragraph, credit)).to_slack()


def _lead(land: list[warning.Alert]) -> str:
    """1문단 — 발효 중인 특보는 수준별 시도, 예비특보는 종류만(지역·때는 아래 특보 문단)."""
    issued: dict[str, list[str]] = {}
    for a in land:
        if a.level != "예비":
            issued.setdefault(a.kind + a.level, []).extend(map(warning.short_province, warning.provinces([a])))
    ahead = "·".join(dict.fromkeys(a.kind for a in land if a.level == "예비"))
    if not issued:
        return f"지금 {ahead} 예비특보가 나와 있습니다."
    # 시도가 같은 특보는 한 번에 — «강원도에 대설경보, 강원도에 대설주의보» 처럼 되풀이하지 않게
    grouped: dict[tuple[str, ...], list[str]] = {}
    for name, where in issued.items():
        grouped.setdefault(tuple(dict.fromkeys(where)), []).append(name)
    # 굵게는 조사까지 — 닫는 별표 바로 뒤에 글자가 붙으면 슬랙이 굵게로 읽지 않음
    named = ", ".join(f"*{'·'.join(where)}에* {'·'.join(names)}" for where, names in grouped.items())
    return f"지금 {named}가 내려져 있습니다." + (f" {ahead} 예비특보도 나와 있습니다." if ahead else "")


def _tips(land: list[warning.Alert]) -> str:
    """2문단 — 종류마다 걸린 가장 높은 수준의 권하는 말, 높은 수준부터 두 문장까지. 예비특보는 그 종류의 첫 수준 말."""
    top: dict[str, str] = {}
    for a in land:
        if RANK.get(a.level, -1) >= RANK.get(top.get(a.kind, ""), -1):
            top[a.kind] = a.level
    tips = []
    for kind, level in sorted(top.items(), key=lambda pair: -RANK.get(pair[1], -1)):
        emoji, says = WARNING_TIPS.get(kind, ("", {}))
        tip = says.get(level) or (next(iter(says.values()), None) if level == "예비" else None)
        if tip is None:
            log.warning("특보 조언 표에 없는 종류·수준 — %s %s. 발표기준이 바뀌었으면 WARNING_TIPS 를 맞출 것", kind, level)
            continue
        tips.append(f"{emoji} {tip}")
    return " ".join(tips[:THEME_SENTENCES]) or CLOSING
