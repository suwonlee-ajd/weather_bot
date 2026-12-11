"""규칙 기반 주간 본문 — 모델 없이 카드 문구와 두 문단 본문을 만듦."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from src.advice.phrases import PRECIP_STEMS, TEMP_STEMS
from src.advice.rules import (
    BIG_SPREAD,
    MIXED,
    RAIN,
    Advice,
    build_advice,
    first_three,
    precip_days,
)
from src.common.text import short_day_label
from src.season.narrative import nearest_first
from src.weekly.forecast import Section, Source, WeekForecast


@dataclass
class Written:
    lead: str
    sections: list[Section] = field(default_factory=list)
    alerts: list[dict[str, str]] = field(default_factory=list)
    body: str = ""


MAX_SECTIONS = 5  # 많으면 원본 캡처처럼 보이지 않음


# 예: "○ (기온) 이번 예보기간 아침 기온은 14~21℃, ..."
NARRATIVE_RE = re.compile(r"^[□○]\s*\(([^)]+)\)\s*(.+)$")


def official_sections(week: WeekForecast) -> list[Section]:
    """예보관 문장을 그대로 카드 불릿으로 씀 — 지어낼 여지가 없고, 괄호 머리말이 곧 라벨임."""
    sections: list[Section] = []
    seen: set[str] = set()
    for narrative in nearest_first(week.narratives):
        source = [Source(narrative.title, narrative.url)]
        for line in narrative.lines:
            m = NARRATIVE_RE.match(line)
            if not m:
                continue
            head_text, text = m.group(1).strip(), m.group(2).strip()
            # 종합은 본문 1문단, 기온은 카드 리드에 이미 들어감
            if head_text.startswith(("종합", "기온")) or text in seen:
                continue
            seen.add(text)
            # 머리말에 기간이 붙어 오기도 함 — "오늘~그글피, 10~14일"
            label, _, period = head_text.partition(",")
            sections.append(Section(label.strip(), period.strip(), text, source))
    return sections[:MAX_SECTIONS]


def _lead(week: WeekForecast) -> str:
    morning, noon = week.morning_range, week.noon_range
    if morning and noon:
        return (
            f"이번 주 {week.area} 아침 기온은 {morning[0]:.0f}~{morning[1]:.0f}℃, "
            f"낮 기온은 {noon[0]:.0f}~{noon[1]:.0f}℃ 분포가 예상됩니다."
        )
    return f"이번 주 {week.area} 예보입니다."


def _range_sections(week: WeekForecast) -> list[Section]:
    """예보관 서술이 없을 때의 카드 불릿 — 초반·중후반·주말의 기온 범위."""
    sections: list[Section] = []
    for label, lo, hi in (("초반", 0, 2), ("중후반", 2, 5), ("주말 전망", 5, 7)):
        chunk = [d for d in week.days[lo:hi] if d.is_complete]
        if not chunk:
            continue
        mins = [v for d in chunk for v in (d.tmin_lo, d.tmin_hi) if v is not None]
        maxs = [v for d in chunk for v in (d.tmax_lo, d.tmax_hi) if v is not None]
        sections.append(
            Section(
                label,
                f"{chunk[0].date:%-m월 %-d일}~{chunk[-1].date:%-d일}",
                f"아침 기온은 {min(mins):.0f}~{max(mins):.0f}℃, "
                f"낮 기온은 {max(maxs):.0f}℃ 안팎까지 오르겠습니다.",
                week.sources,
            )
        )
    return sections


def _weather_paragraph(week: WeekForecast) -> str:
    """1문단은 문장으로 맺음 — 규칙 기반 2문단(조언)은 모델처럼 «~사오니» 를 이어받지 못함."""
    morning, noon = week.morning_range, week.noon_range
    spreads = [
        d.tmax_mid - d.tmin_mid for d in week.days if d.tmin_mid is not None and d.tmax_mid is not None
    ]
    wet = list(precip_days(week.days))

    weather: list[str] = []
    if morning and noon:
        weather.append(
            f"이번 주 {week.area} 출/퇴근 날씨는 아침 *{morning[0]:.0f}~{morning[1]:.0f}℃*, "
            f"낮 *{noon[0]:.0f}~{noon[1]:.0f}℃* 분포가 예상됩니다."
        )
    headline = next(
        (
            re.sub(r"^[□○]\s*\(종합\)\s*", "", n.lines[0]).strip()
            for n in week.narratives
            if n.lines and n.lines[0].startswith("□")
        ),
        "",
    )
    if headline:
        # (종합)은 개조식이라 인용으로 실음
        weather.append(f'기상청은 "*{headline}*"{quote_josa(headline)} 전하고 있습니다.')
    elif spreads and max(spreads) >= BIG_SPREAD:
        weather.append("낮과 아침의 기온차가 큰 한 주가 되겠습니다.")
    elif wet:
        kind = wet[0] if len(wet) == 1 else MIXED
        what = "비가 지나가" if kind == RAIN else PRECIP_STEMS[kind]
        weather.append(f"중간중간 {what}겠습니다.")
    else:
        weather.append("날씨는 큰 변화 없이 이어지겠습니다.")
    return " ".join(weather)


def fallback(week: WeekForecast) -> Written:
    """카드는 예보관 원문, 본문은 규칙 기반 2문단."""
    sections = official_sections(week) or _range_sections(week)
    tips = build_advice(week.days, [line for n in week.narratives for line in n.lines])
    body = _weather_paragraph(week) + "\n\n" + theme_paragraph(tips)
    return Written(lead=_lead(week), sections=sections, alerts=[], body=body)


def quote_josa(text: str) -> str:
    """마지막 한글에 받침이 있으면 «이라고», 없으면 «라고»."""
    last = next((c for c in reversed(text) if "가" <= c <= "힣"), "")
    return "이라고" if last and (ord(last) - ord("가")) % 28 else "라고"


_TEMP_ORDER = tuple(TEMP_STEMS)   # 이 순서로 앞선 조언의 권하는 말·이모지를 씀


THEME_SENTENCES = 2               # 많으면 잔소리가 됨


def theme_paragraph(tips: list[Advice]) -> str:
    """조언을 한 문단으로 엮음 — 같은 날짜·권하는 말이 거듭 나오지 않게 묶음.

    기온·비눈은 날이 달라도 각각 한 문장, 앞과 같은 날이면 «같은 날은», 날짜 없는 조언은 이모지(종류)당 하나.
    굵게는 조사까지 감쌈(*10/7(수)에는*) — 닫는 별표 바로 뒤에 글자가 붙으면 슬랙이 굵게로 읽지 않음.
    """
    groups: dict[object, list[Advice]] = {}
    for i, tip in enumerate(tips):
        key = "기온" if tip.kind in TEMP_STEMS else "강수" if tip.kind in PRECIP_STEMS else i if tip.dates else tip.emoji
        groups.setdefault(key, []).append(tip)
    if not groups:
        return "이번 주도 무탈하게 보내시길 바랍니다. :sunny:"

    picked = [sorted(g, key=lambda t: _TEMP_ORDER.index(t.kind)) if g[0].kind in TEMP_STEMS else g
              for g in list(groups.values())[:THEME_SENTENCES]]
    emoji = picked[0][0].emoji
    picked.sort(key=lambda g: min((t.dates[0] for t in g if t.dates), default=dt.date.min))

    sentences: list[str] = []
    prev: tuple = ()
    for group in picked:
        lead = group[0]
        if lead.kind in PRECIP_STEMS:
            # «*12/14(월)에는* 비가 오고, *12/16(수)에는* 눈이 오겠습니다» — 권하는 말은 미끄러운 쪽(lead)
            clause = "고, ".join(
                ("같은 날은" if t.dates == prev else
                 f"*{first_three([short_day_label(d) for d in t.dates], '·')}에는*") + f" {PRECIP_STEMS[t.kind]}"
                for t in sorted(group, key=lambda t: t.dates[0]))
            sentences.append(f"{clause}겠습니다. {lead.act}")
            prev = lead.dates if len(group) == 1 else ()
        elif lead.kind in TEMP_STEMS:
            by_day: dict[dt.date, list[Advice]] = {}
            for t in sorted(group, key=lambda t: (t.dates[0], _TEMP_ORDER.index(t.kind))):
                by_day.setdefault(t.dates[0], []).append(t)
            clause = "고, ".join(
                f"*{short_day_label(day)}에는* "
                + "고 ".join(TEMP_STEMS[t.kind].format(v=t.value) for t in same_day)
                for day, same_day in by_day.items()
            )
            sentences.append(f"{clause}겠습니다. {lead.act}")
            prev = tuple(by_day) if len(by_day) == 1 else ()
        else:
            sentences.append(lead.text)
            prev = ()
    return f"{' '.join(sentences)} {emoji}"
