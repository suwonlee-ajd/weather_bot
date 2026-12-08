"""이번 주 날씨 지도 — 요일별 작은 지도 7장에 도시 9곳의 하늘상태 그림과 아침 최저/낮 최고.

일반인은 일기도가 아니라 뉴스의 지역별 날씨 그림을 봄(사용자 결정) — 그래서 표가 아니라 지도에 그림을 띄움.
가까운 날(D+0~D+4)은 도시별 동네예보, 먼 날은 1번 날씨가 받은 중기예보 격자의 도시 값.
"""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from src.common.browser import capture
from src.common.text import short_day_label
from src.kma.dong_forecast import DongError, fetch_dong
from src.season.basemap import BASE_CSS, MAP_H, MAP_W, MapInfo, basemap, emoji, place
from src.season.mapcard import Card, icon, legend
from src.season.places import LAT_LON

log = logging.getLogger(__name__)

INFO = MapInfo("날씨", "weather-map", "요일별 도시 9곳의 하늘상태와 아침 최저·낮 최고 기온 지도(기상청)",
               heading="이번 주 날씨 지도")
SOURCES = "기상청 동네예보(가까운 날) · 중기예보(먼 날)"

# 지도 도시 → 동네예보 코드(기상청 행정구역, 2026-12 조회). 수도권은 점이 붙어 서울만, 광주는 find_wide 와 같은 북구.
# shortcut: 코드를 박아 둠 — 행정구역이 바뀌어 동네예보가 실패하면 그 도시만 빠짐(로그 경고), 그때 dong_zone 으로 다시 찾음
CITIES: dict[str, str] = {
    "서울": "1100000000", "춘천": "5111000000", "강릉": "5115000000", "대전": "3000000000",
    "전주": "5211100000", "광주": "1230000000", "대구": "2700000000", "부산": "2600000000",
    "제주": "5000000000",
}
LEFT = {"서울"}             # 기온 글자를 그림 왼쪽에 — 오른쪽이면 춘천과 겹침
TIMEOUT_SEC = 10.0

# 하늘상태 낱말 → 그림. 앞의 것이 먼저 — 비/눈 은 눈 그림(멘션 SKY_EMOJI 와 같은 순서)
ICONS: tuple[tuple[str, str], ...] = (
    ("눈", "snowcloud"), ("비", "rain"), ("소나기", "rain"), ("빗방울", "rain"),
    ("흐림", "cloud"), ("구름", "partly"), ("맑음", "sun"),
)
KEY = (("sun", "맑음"), ("partly", "구름많음"), ("cloud", "흐림"), ("rain", "비"), ("snowcloud", "눈·비/눈"))

MINI_W = 262                # 요일 지도 한 장의 폭(px) — 4열
ICON = 38                   # 그림·글자 크기는 지도 단위(바탕 지도 폭 MAP_W 기준)
FONT = 17


@dataclass(frozen=True)
class Cell:
    sky: str
    low: float
    high: float


def sky_icon(sky: str) -> str | None:
    return next((name for word, name in ICONS if word in sky), None)


def _near() -> dict[str, dict[dt.date, Cell]]:
    """도시별 동네예보. 못 받은 도시는 비움 — 그 도시만 지도에서 빠짐."""
    def one(name: str) -> dict[dt.date, Cell]:
        try:
            fc = fetch_dong(CITIES[name], name, timeout=TIMEOUT_SEC)
        except DongError as exc:
            log.warning("날씨 지도 — %s 동네예보를 받지 못해 가까운 날에서 뺍니다: %s", name, exc)
            return {}
        return {d: Cell(sky, lo, hi) for d, lo, hi, sky, _ in fc.daily_summary() if sky_icon(sky)}

    with ThreadPoolExecutor(4, thread_name_prefix="weather-map") as pool:
        return dict(zip(CITIES, pool.map(one, CITIES), strict=True))


def week_cells(days: Sequence) -> dict[dt.date, dict[str, Cell]]:
    """날짜 → 도시 → 칸. days 는 DayForecast 처럼 date · cities · city_sky 를 가진 것. 동네예보가 있으면 그것을 씀."""
    near = _near()
    out: dict[dt.date, dict[str, Cell]] = {}
    for d in days:
        row: dict[str, Cell] = {}
        for name in CITIES:
            if cell := near[name].get(d.date):
                row[name] = cell
            elif name in d.cities and sky_icon(sky := d.city_sky.get(name) or ""):
                row[name] = Cell(sky, *d.cities[name])
        out[d.date] = row
    return out


def _xy(name: str) -> tuple[float, float]:
    lat, lon = LAT_LON[name]
    return place(lon, lat)


def _mini(marks: str, label: str) -> str:
    w, h = MINI_W, MINI_W * MAP_H / MAP_W
    return (f'<svg width="{w}" height="{h:.0f}" viewBox="0 0 {MAP_W:.0f} {MAP_H:.0f}" overflow="visible" '
            f'role="img" aria-label="{label}">{basemap()}{marks}</svg>')


def _day(date: dt.date, row: Mapping[str, Cell]) -> str:
    marks = []
    for name, cell in row.items():
        x, y = _xy(name)
        left = name in LEFT
        tx = x - ICON / 2 - 2 if left else x + ICON / 2 + 2
        marks.append(emoji(sky_icon(cell.sky), x, y, ICON))
        marks.append(f'<text class="tt" x="{tx:.1f}" y="{y + FONT * 0.35:.1f}" '
                     f'text-anchor="{"end" if left else "start"}"><tspan class="lo">{cell.low:.0f}</tspan>'
                     f'<tspan class="sl">/</tspan><tspan class="hi">{cell.high:.0f}</tspan></text>')
    empty = "" if row else '<div class="empty">예보 없음</div>'
    return (f'<div class="day{"" if row else " none"}"><h2>{short_day_label(date)}</h2>'
            f'{_mini("".join(marks), f"{short_day_label(date)} 도시별 날씨")}{empty}</div>')


def _key() -> str:
    """여덟째 칸 — 도시 이름과 그림 뜻."""
    names = "".join(f'<text class="nm" x="{x:.1f}" y="{y + FONT * 0.35:.1f}">{name}</text>'
                    for name in CITIES for x, y in (_xy(name),))
    pics = legend((icon(emoji(n, 0, 0, 18), 18), text) for n, text in KEY)
    return f'<div class="day key"><h2>도시</h2>{_mini(names, "지도의 도시 이름")}{pics}</div>'


def build_html(cells: Mapping[dt.date, Mapping[str, Cell]], week_start: dt.date) -> str:
    days = "".join(_day(date, row) for date, row in sorted(cells.items()))
    lead = (("읽는 법", '<span class="lo">아침 최저</span> / <span class="hi">낮 최고</span> ℃ · '
                        "그림은 그날 하늘상태 — 비·눈이 몇 시간이라도 있으면 비·눈"),)
    foot = f"{SOURCES}<br>도시 한 곳의 예보라 산지·해안은 다를 수 있습니다."
    return Card(INFO.title, week_start, lead, f'<div class="days">{days}{_key()}</div>', foot).html(CSS)


def render_png(cells: Mapping[dt.date, Mapping[str, Cell]], week_start: dt.date, *, scale: int = 2) -> bytes:
    return capture(build_html(cells, week_start), scale=scale)


CSS = BASE_CSS + f"""
#card {{ width: {4 * MINI_W + 3 * 14 + 48}px; }}
.lead {{ background: #eef4fb; }}
.lead .k {{ width: 52px; }}
.days {{ display: grid; grid-template-columns: repeat(4, {MINI_W}px); gap: 10px 14px; }}
.day {{ position: relative; }}
.day h2 {{ font-size: 13.5px; }}
.day.none svg {{ opacity: .4; }}
.empty {{ position: absolute; top: 46%; width: 100%; text-align: center; color: var(--muted); font-size: 13px; }}
.tt {{ font-size: {FONT}px; font-weight: 700; paint-order: stroke; stroke: #ffffff; stroke-width: 4px;
       stroke-linejoin: round; font-variant-numeric: tabular-nums; }}
.lo {{ fill: #2f6bd8; color: #2f6bd8; }}
.hi {{ fill: #d8432f; color: #d8432f; }}
.sl {{ fill: var(--muted); }}
.nm {{ font-size: {FONT + 1}px; font-weight: 700; fill: var(--ink); text-anchor: middle; paint-order: stroke;
       stroke: #ffffff; stroke-width: 4px; stroke-linejoin: round; }}
.key .legend {{ margin-top: 0; }}
"""
