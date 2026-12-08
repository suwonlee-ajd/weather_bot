"""중기예보 — 분포도 격자에서 도시별 아침 최저·낮 최고와 하늘상태를 읽어 날짜별로 모음 (D+4~D+10).

2026-11 날씨누리 개편으로 페이지의 도시별 표가 없어지고 격자(Zarr) 지도만 남음. 숫자는 지도와 같은
격자에서 도시 좌표 칸을 골라 읽고, 페이지에서는 구역 종합 서술과 발표 시각만 가져옴.
격자는 18시(KST) 발표분만 올라옴 — 파일 이름 시각은 UTC 09시.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

from src.common.cache import get_or_set
from src.common.config import KST, UTC
from src.kma.grid import TTL_SEC, GridStore, nearest_cells, open_store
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

# 조각 받기를 겹쳐 돌림 — 부를 때마다 스레드를 새로 띄우지 않게 하나를 같이 씀.
# 서술 페이지는 따로 — 다른 지역의 조각 줄 뒤에서 기다리지 않게
_POOL = ThreadPoolExecutor(4, thread_name_prefix="mid-grid")
_PAGE_POOL = ThreadPoolExecutor(2, thread_name_prefix="mid-page")
# 격자 모양이 바뀌었을 때 나는 오류 — ScrapeError 로 바꿔 통보문 구간은 살림 (scrape_range 가 그것만 받음)
GRID_ERRORS = (KeyError, IndexError, TypeError, ValueError, RuntimeError)


def _mode[T](values: Iterable[T]) -> T | None:
    counts = Counter(values)
    return counts.most_common(1)[0][0] if counts else None


def _base_times(now: dt.datetime) -> list[dt.datetime]:
    """올라왔을 만한 발표 시각(UTC 09시), 최신부터. 18시 발표분이 늦게 올라오면 하루 전으로."""
    utc = now.astimezone(UTC)
    first = utc.replace(hour=9, minute=0, second=0, microsecond=0)
    if utc < first:
        first -= dt.timedelta(days=1)
    return [first - dt.timedelta(days=i) for i in range(3)]


def _open(now: dt.datetime) -> tuple[GridStore, GridStore | None, dt.datetime]:
    tried = _base_times(now)
    for base in tried:
        stamp = f"{base:%Y%m%d%H%M}"
        daily = open_store(f"{GRID_DIR}/{DAILY}_{stamp}.zarr")
        if daily is not None:
            return daily, open_store(f"{GRID_DIR}/{STEPS}_{stamp}.zarr"), base
    raise ScrapeError(f"중기예보 격자를 찾지 못했습니다 ({', '.join(f'{b:%Y%m%d%H%M}' for b in tried)} UTC)")


def _times(store: GridStore) -> list[dt.datetime]:
    """time 축 → KST 시각. 단위 문자열의 기준 시각은 UTC."""
    m = UNITS_RE.search(store.attrs("time").get("units", ""))
    if not m:
        raise ScrapeError(f"{store.url} time 단위를 읽지 못했습니다: {store.attrs('time')}")
    unit, day, hh, mm = m.groups()
    origin = dt.datetime.fromisoformat(f"{day}T{hh}:{mm}").replace(tzinfo=UTC)
    step = dt.timedelta(days=1) if unit == "days" else dt.timedelta(hours=1)
    return [(origin + int(v) * step).astimezone(KST) for v in store.read("time")]


def _read_many(store: GridStore, wants: list[tuple[str, int]]) -> dict[tuple[str, int], np.ndarray]:
    """(변수, 시간 번호) 들을 한꺼번에 받음."""
    return dict(zip(wants, _POOL.map(lambda w: store.read(*w), wants), strict=True))


def _cells(daily: GridStore, region: Region) -> dict[str, tuple[int, int]]:
    def find() -> dict[str, tuple[int, int]]:
        valid = ~np.isnan(daily.read("TMX", 0))
        return nearest_cells(daily.read("lat"), daily.read("lon"), valid,
                             {name: LAT_LON[name] for name in region.cities})
    return get_or_set(("mid-cells", daily.url, region.key), TTL_SEC, find)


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


def _city_skies(sky: list[np.ndarray], rpos: list[np.ndarray], pty: list[np.ndarray | None],
                cells: dict[str, tuple[int, int]]) -> dict[str, str]:
    """하루 낮 칸들 → 도시마다 '구름많음' / '흐림, 비'. 값이 없는 도시는 뺌."""
    labels: dict[str, str] = {}
    for name, cell in cells.items():
        code = _mode(int(round(g[cell])) for g in sky if not math.isnan(g[cell]))
        base = SKY_LABEL.get(code) if code is not None else None
        if base is None:
            continue
        wet = [code for r, p in zip(rpos, pty, strict=True)
               if p is not None and r[cell] >= RAIN_FROM and not math.isnan(p[cell])
               and (code := int(round(p[cell]))) in PTY_LABEL]
        kind = _mode(wet)
        labels[name] = f"{base}, {PTY_LABEL[kind]}" if kind is not None else base
    return labels


def _add_sky(steps: GridStore, cells: dict[str, tuple[int, int]], days: dict[dt.date, ScrapedDay]) -> None:
    by_date: dict[dt.date, list[int]] = {}
    for i, t in enumerate(_times(steps)):
        if t.date() in days and t.hour in DAY_HOURS:
            by_date.setdefault(t.date(), []).append(i)
    idx = [i for ids in by_date.values() for i in ids]
    got = _read_many(steps, [(v, i) for v in ("SKY", "RPOS") for i in idx])
    # 강수형태는 보통 이상인 칸이 있는 시각만 받음
    wet = [i for i in idx if any(got["RPOS", i][c] >= RAIN_FROM for c in cells.values())]
    got |= _read_many(steps, [("PTY", i) for i in wet])
    for date, ids in by_date.items():
        skies = _city_skies([got["SKY", i] for i in ids], [got["RPOS", i] for i in ids],
                            [got.get(("PTY", i)) for i in ids], cells)
        days[date].city_sky = skies
        days[date].sky = _mode(skies.values())     # 전국은 도시들 중 가장 많은 것


def _page(region: Region) -> tuple[dt.datetime | None, list[str]]:
    """구역 종합 서술과 발표 시각 — 숫자는 격자에서 읽어 이것이 실패해도 진행."""
    try:
        soup = _get_soup(f"{MID_URL}?stnId1={region.notice_stn}")
    except (requests.RequestException, ScrapeError) as exc:
        log.warning("중기예보 서술을 받지 못함 — 숫자만 씀: %s", exc)
        return None, []
    return _issued_at(soup), _narrative_lines(soup)


def _read_days(daily: GridStore, steps: GridStore | None, base: dt.datetime,
               region: Region) -> dict[dt.date, ScrapedDay]:
    dates = [t.date() for t in _times(daily)]
    cells = _cells(daily, region)
    if not cells:
        raise ScrapeError(f"중기예보 격자에서 {region.label} 도시 칸을 하나도 찾지 못했습니다")
    got = _read_many(daily, [(v, t) for v in ("TMN", "TMX") for t in range(len(dates))])
    days = _temperatures(dates, [got["TMN", t] for t in range(len(dates))],
                         [got["TMX", t] for t in range(len(dates))], cells)
    if not days:
        raise ScrapeError(f"{daily.url} 격자에서 기온을 하나도 읽지 못했습니다")
    if steps is not None:
        _add_sky(steps, cells, days)
    else:
        log.warning("중기예보 하늘상태 격자(%s_%s)가 없어 기온만 씀", STEPS, f"{base:%Y%m%d%H%M}")
    return days


def fetch_mid_term(now: dt.datetime, region: Region = NATIONWIDE) -> tuple[dict[dt.date, ScrapedDay], Narrative]:
    try:
        daily, steps, base = _open(now)
        page = _PAGE_POOL.submit(_page, region)     # 격자를 찾은 뒤에만, 조각 받기와 겹쳐 받음
        days = _read_days(daily, steps, base, region)
    except ScrapeError:
        raise
    except GRID_ERRORS as exc:
        raise ScrapeError(f"중기예보 격자를 읽지 못했습니다 — 모양이 바뀌었을 수 있음 "
                          f"({type(exc).__name__}: {exc})") from exc

    issued, lines = page.result()
    grid_issued = base.astimezone(KST)
    if issued and issued != grid_issued:
        # 서술은 페이지 발표분, 숫자는 격자 발표분 — 둘이 어긋난 회차를 나중에 추적할 수 있게
        log.info("중기예보 서술 발표(%s)와 격자 발표(%s)가 다름", issued, grid_issued)
    title = "기상청 중기예보" if region is NATIONWIDE else f"기상청 중기예보 ({region.label})"
    return days, Narrative(title, f"{MID_URL}?stnId1={region.notice_stn}", issued or grid_issued, lines)
