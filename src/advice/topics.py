"""관심사(옷차림 · 우산 · 야외 · 빨래 · 세차)를 물었을 때의 조언 — 질문에서 관심사를 알아보고 수치로 답함."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from src.advice.phrases import (
    UMBRELLA_NO_LINES,
    UMBRELLA_RAIN_LINES,
    UMBRELLA_RAIN_SNOW_LINES,
    UMBRELLA_SNOW_LINES,
    WEAR_COLD_LINES,
    WEAR_MILD_LINES,
    WEAR_RAIN_LINES,
    WEAR_RAIN_SNOW_LINES,
    WEAR_SNOW_LINES,
    WEAR_SPREAD_LINES,
    WEAR_WARM_LINES,
)
from src.advice.rules import (
    BIG_SPREAD,
    COLD_MORNING,
    HEAT_WAVE,
    MIXED,
    PRECIP_ADVICE,
    RAIN,
    SNOW,
    WARM_DAY,
    Advice,
    _days_text,
    _pick,
    _spread,
    precip_days,
    precip_kind,
)

TOPICS: dict[str, tuple[str, ...]] = {
    # '입' 은 자주 오는 활용형만 — 어미를 일일이 적을 수는 없음
    "옷차림": ("뭐 입", "옷", "입고", "입어", "입을", "입나", "입지", "입어야", "입야",
             "복장", "차림", "겉옷", "코트", "패딩", "반팔", "우비"),
    "우산": ("우산", "비 와", "비와", "비 올", "비올", "장화", "방수"),
    "야외": ("등산", "산행", "캠핑", "나들이", "소풍", "피크닉", "운동", "러닝",
             "자전거", "골프", "낚시", "바다", "해변", "야외", "산책", "축제"),
    "빨래": ("빨래", "세탁", "건조"),
    "세차": ("세차",),
}


def detect_topic(text: str) -> str | None:
    flat = (text or "").replace(" ", "")
    for topic, words in TOPICS.items():
        if any(w.replace(" ", "") in flat for w in words):
            return topic
    return None


@dataclass(frozen=True)
class _Days:
    """조언의 근거 — 기온이 다 있는 날들과 거기서 뽑은 날."""
    usable: list
    wet: dict[str, list]
    fine: list
    clear: list
    low: float            # 가장 추운 아침
    high: float           # 가장 더운 낮
    ref: dt.date          # 문장을 고르는 날짜
    region: str


_UMBRELLA = {SNOW: UMBRELLA_SNOW_LINES, MIXED: UMBRELLA_RAIN_SNOW_LINES, RAIN: UMBRELLA_RAIN_LINES}
_WEAR_WET = {SNOW: WEAR_SNOW_LINES, MIXED: WEAR_RAIN_SNOW_LINES, RAIN: WEAR_RAIN_LINES}


def _wet_lines(w: _Days, tables: dict[str, tuple[str, ...]]) -> list[Advice]:
    """형태마다 한 줄 — 한 칸씩 밀어 골라 줄끼리 같은 꼴이 되지 않게."""
    return [Advice(PRECIP_ADVICE[kind][0], _pick(tables[kind], w.ref, w.region, i).format(days=_days_text(ds)))
            for i, (kind, ds) in enumerate(w.wet.items())]


def _wet_tip(w: _Days, tail: str, fine_tail: str) -> list[Advice]:
    """«*12/14*에 비, *12/16*에 눈 소식이 {tail}» — 날짜 순. 갠 날이 있으면 뒤에 붙임."""
    items = sorted(w.wet.items(), key=lambda pair: pair[1][0].date)
    said = ", ".join(f"{_days_text(ds)}에 {'비나 눈' if kind == MIXED else kind}" for kind, ds in items)
    if w.fine:
        tail += f" {_days_text(w.fine)}{fine_tail}"
    return [Advice(PRECIP_ADVICE[items[0][0]][0], f"{said} 소식이 {tail}")]


def _umbrella(w: _Days) -> list[Advice]:
    return _wet_lines(w, _UMBRELLA) or [Advice(":sunny:", _pick(UMBRELLA_NO_LINES, w.ref, w.region))]


def _wear(w: _Days) -> list[Advice]:
    lo, hi = w.low, w.high
    spread = max((v for d in w.usable if (v := _spread(d)) is not None), default=0)
    if spread >= BIG_SPREAD:
        out = [Advice(":thermometer:", _pick(WEAR_SPREAD_LINES, w.ref, w.region).format(lo=lo, hi=hi, gap=spread))]
    elif lo <= COLD_MORNING:
        out = [Advice(":cold_face:", _pick(WEAR_COLD_LINES, w.ref, w.region).format(t=lo))]
    elif hi >= WARM_DAY:
        out = [Advice(":sunny:", _pick(WEAR_WARM_LINES, w.ref, w.region).format(t=hi))]
    else:
        out = [Advice(":relieved:", _pick(WEAR_MILD_LINES, w.ref, w.region).format(lo=lo, hi=hi))]
    return out + _wet_lines(w, _WEAR_WET)


def _outdoor(w: _Days) -> list[Advice]:
    if w.wet:
        return _wet_tip(w, "있습니다.", "이 나아 보여요.")
    if w.high >= HEAT_WAVE:
        return [Advice(":sun_with_face:",
                       f"낮 최고 {w.high:.0f}도까지 올라 한낮 활동은 무리입니다. "
                       "이른 아침이나 해질 무렵이 낫겠어요.")]
    best = w.clear or w.usable
    return [Advice(":sunny:",
                   f"{_days_text(best)}이 좋겠습니다. "
                   f"아침 {w.low:.0f}도로 쌀쌀하니 겉옷 하나 챙기세요.")]


def _chores(w: _Days, topic: str) -> list[Advice]:
    if w.wet:
        return _wet_tip(w, "있어 피하시는 게 좋겠습니다.", "을 노려보세요.")
    if w.clear:
        what = "잘 마르겠습니다" if topic == "빨래" else "괜찮겠습니다"
        return [Advice(":sunny:", f"{_days_text(w.clear)}이 맑아 {what}.")]
    return [Advice(":cloud:", "당분간 흐리지만 비 소식은 없습니다.")]


def topic_advice(topic: str, days, region: str = "") -> list[Advice]:
    usable = [d for d in days if d.tmin_lo is not None and d.tmax_hi is not None]
    if not usable:
        return []
    w = _Days(
        usable=usable,
        wet=precip_days(usable),
        fine=[d for d in usable if not precip_kind(d)],
        clear=[d for d in usable if "맑" in (d.sky or "") and (d.pop or 0) < 30],
        low=min(d.tmin_lo for d in usable),
        high=max(d.tmax_hi for d in usable),
        # 가장 이른 날로 고름 — 같은 기간이면 몇 번 물어도 같은 문장
        ref=min(d.date for d in usable),
        region=region,
    )
    if topic == "우산":
        return _umbrella(w)
    if topic == "옷차림":
        return _wear(w)
    if topic == "야외":
        return _outdoor(w)
    if topic in ("빨래", "세차"):
        return _chores(w, topic)
    return []
