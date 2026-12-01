"""중기예보 — 분포도 격자에서 도시별 아침 최저·낮 최고와 하늘상태를 읽어 날짜별로 모음 (D+4~D+10).

2026-11 날씨누리 개편으로 페이지의 도시별 표가 없어지고 격자(Zarr) 지도만 남음. 숫자는 지도와 같은
격자에서 도시 좌표 칸을 골라 읽고, 페이지에서는 종합 서술과 발표 시각만 가져옴.
격자는 18시(KST) 발표분만 올라옴 — 파일 이름 시각은 UTC 09시.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

from src.common.config import KST
from src.kma.grid import GridStore, nearest_cells, open_store
from src.kma.page import (
    BASE,
    Narrative,
    ScrapedDay,
    ScrapeError,
    _get_soup,
    _issued_at,
    _narrative_lines,
)
from src.kma.regions import NATIONWIDE, Region
from src.season.places import LAT_LON

log = logging.getLogger(__name__)

MID_URL = f"{BASE}/w/forecast/overall/mid-term.do"
GRID_DIR = f"{BASE}/minio/kma-weather/service/kr-medm"
DAILY = "DFS_MEDM_GRD_GEMD_HR12_DAILY"   # TMX·TMN 하루 한 장
STEPS = "DFS_MEDM_GRD_GEMD_HR36"         # SKY·RPOS·PTY 3~6시간 간격

SKY_LABEL = {1: "맑음", 3: "구름많음", 4: "흐림"}
PTY_LABEL = {1: "비", 2: "비/눈", 3: "눈", 4: "소나기"}
# RPOS 는 백분율이 아닌 네 단계(0 거의없음 ~20%, 1 조금 20~40%, 2 보통 40~70%, 3 높음 70%~).
# 지어낸 백분율을 pop 에 넣지 않고, 보통 이상이면 하늘상태 글자에 강수형태를 붙임
RAIN_FROM = 2
DAY_HOURS = range(6, 19)   # 하늘상태는 낮 시간 칸만 — 밤 구름이 '흐림' 으로 끌지 않게

UNITS_RE = re.compile(r"(days|hours) since (\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})")


def _base_times(now: dt.datetime) -> list[str]:
    """올라왔을 만한 발표 시각, 최신부터. 18시 발표분이 늦게 올라오면 하루 전으로."""
    utc = now.astimezone(dt.UTC)
    first = utc.date() if utc.hour >= 9 else utc.date() - dt.timedelta(days=1)
    return [f"{first - dt.timedelta(days=i):%Y%m%d}0900" for i in range(3)]


def _open(now: dt.datetime) -> tuple[GridStore, GridStore | None, str]:
    for base in _base_times(now):
        daily = open_store(f"{GRID_DIR}/{DAILY}_{base}.zarr")
        if daily is not None:
            return daily, open_store(f"{GRID_DIR}/{STEPS}_{base}.zarr"), base
    raise ScrapeError(f"중기예보 격자를 찾지 못했습니다 ({', '.join(_base_times(now))} UTC)")


def _times(store: GridStore) -> list[dt.datetime]:
    """time 축 → KST 시각. 단위 문자열의 기준 시각은 UTC."""
    m = UNITS_RE.search(store.attrs("time").get("units", ""))
    if not m:
        raise ScrapeError(f"{store.url} time 단위를 읽지 못했습니다: {store.attrs('time')}")
    unit, day, hh, mm = m.groups()
    origin = dt.datetime.fromisoformat(f"{day}T{hh}:{mm}").replace(tzinfo=dt.UTC)
    step = dt.timedelta(days=1) if unit == "days" else dt.timedelta(hours=1)
    return [(origin + int(v) * step).astimezone(KST) for v in store.read("time")]


def _cells(daily: GridStore, region: Region) -> dict[str, tuple[int, int]]:
    lat, lon = daily.read("lat"), daily.read("lon")
    valid = ~np.isnan(daily.read("TMX", 0))
    return nearest_cells(lat, lon, valid, {name: LAT_LON[name] for name in region.cities})


def _temperatures(dates: list[dt.date], tmn: list[np.ndarray], tmx: list[np.ndarray],
                  cells: dict[str, tuple[int, int]]) -> dict[dt.date, ScrapedDay]:
    """날짜별 격자 두 장 → 도시별 (최저, 최고) 와 그 분포 범위."""
    out: dict[dt.date, ScrapedDay] = {}
    for date, lo_grid, hi_grid in zip(dates, tmn, tmx, strict=True):
        cities: dict[str, tuple[float, float]] = {}
        for name, cell in cells.items():
            lo, hi = float(lo_grid[cell]), float(hi_grid[cell])
            if not (math.isnan(lo) or math.isnan(hi)):
                cities[name] = (round(lo, 1), round(hi, 1))
        if cities:
            lows, highs = [v[0] for v in cities.values()], [v[1] for v in cities.values()]
            out[date] = ScrapedDay(date, min(lows), max(lows), min(highs), max(highs),
                                   source="중기예보", cities=cities)
    return out


def _day_sky(sky: list[np.ndarray], rpos: list[np.ndarray], pty: list[np.ndarray | None],
             cells: dict[str, tuple[int, int]]) -> str | None:
    """하루 낮 칸들 → 도시마다 '구름많음' / '흐림, 비' 를 정하고 가장 많은 것."""
    labels: list[str] = []
    for cell in cells.values():
        codes = [int(round(g[cell])) for g in sky if not math.isnan(g[cell])]
        base = SKY_LABEL.get(Counter(codes).most_common(1)[0][0]) if codes else None
        if base is None:
            continue
        wet = [int(round(p[cell])) for r, p in zip(rpos, pty, strict=True)
               if p is not None and r[cell] >= RAIN_FROM and int(round(p[cell])) in PTY_LABEL]
        labels.append(f"{base}, {PTY_LABEL[Counter(wet).most_common(1)[0][0]]}" if wet else base)
    return Counter(labels).most_common(1)[0][0] if labels else None


def _add_sky(steps: GridStore, cells: dict[str, tuple[int, int]], days: dict[dt.date, ScrapedDay]) -> None:
    by_date: dict[dt.date, list[int]] = {}
    for i, t in enumerate(_times(steps)):
        if t.date() in days and t.hour in DAY_HOURS:
            by_date.setdefault(t.date(), []).append(i)
    idx = [i for v in by_date.values() for i in v]
    with ThreadPoolExecutor(4) as pool:
        sky = dict(zip(idx, pool.map(lambda i: steps.read("SKY", i), idx), strict=True))
        rpos = dict(zip(idx, pool.map(lambda i: steps.read("RPOS", i), idx), strict=True))
        # 강수형태는 보통 이상인 칸이 있는 시각만 받음
        wet = [i for i in idx if any(rpos[i][c] >= RAIN_FROM for c in cells.values())]
        pty = dict(zip(wet, pool.map(lambda i: steps.read("PTY", i), wet), strict=True))
    for date, ids in by_date.items():
        days[date].sky = _day_sky([sky[i] for i in ids], [rpos[i] for i in ids], [pty.get(i) for i in ids], cells)


def _page(url: str) -> tuple[dt.datetime | None, list[str]]:
    """종합 서술과 발표 시각 — 숫자는 격자에서 읽어 이것이 실패해도 진행."""
    try:
        soup = _get_soup(url)
    except (requests.RequestException, ScrapeError) as exc:
        log.warning("중기예보 서술을 받지 못함 — 숫자만 씀: %s", exc)
        return None, []
    return _issued_at(soup), _narrative_lines(soup)


def fetch_mid_term(now: dt.datetime, region: Region = NATIONWIDE) -> tuple[dict[dt.date, ScrapedDay], Narrative]:
    daily, steps, base = _open(now)
    dates = [t.date() for t in _times(daily)]
    cells = _cells(daily, region)
    if not cells:
        raise ScrapeError(f"중기예보 격자에서 {region.label} 도시 칸을 하나도 찾지 못했습니다")
    with ThreadPoolExecutor(4) as pool:
        tmn = list(pool.map(lambda t: daily.read("TMN", t), range(len(dates))))
        tmx = list(pool.map(lambda t: daily.read("TMX", t), range(len(dates))))
    days = _temperatures(dates, tmn, tmx, cells)
    if not days:
        raise ScrapeError(f"{daily.url} 격자에서 기온을 하나도 읽지 못했습니다")
    if steps is not None:
        _add_sky(steps, cells, days)
    else:
        log.warning("중기예보 하늘상태 격자(%s_%s)가 없어 기온만 씀", STEPS, base)

    issued, lines = _page(MID_URL)
    grid_issued = dt.datetime.strptime(base, "%Y%m%d%H%M").replace(tzinfo=dt.UTC).astimezone(KST)
    if issued and issued != grid_issued:
        log.info("중기예보 서술 발표(%s)와 격자 발표(%s)가 다름", issued, grid_issued)
    title = "기상청 중기예보" if region is NATIONWIDE else f"기상청 중기예보 ({region.label})"
    return days, Narrative(title, MID_URL, issued or grid_issued, lines)
