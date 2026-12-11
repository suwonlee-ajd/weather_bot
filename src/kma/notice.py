"""예보 통보문 — 전국 아침·낮 기온 범위와 총괄예보관 서술 (오전 발표 기준 D+0~D+3)."""
from __future__ import annotations

import datetime as dt
import re

from src.kma.page import (
    BASE,
    DOM_RE,
    RANGE_RE,
    Narrative,
    ScrapedDay,
    ScrapeError,
    _get_soup,
    _issued_at,
    _narrative_lines,
    _resolve_date,
)
from src.kma.regions import NATIONWIDE, Region

NOTICE_URL = f"{BASE}/w/forecast/notice.do"


# "○ (오늘, 12일) 가끔 구름많음, ..." 또는 "○ (내일~모레, 9~10일) ..." 꼴의 날짜별 서술 줄
DAILY_LINE_RE = re.compile(r"^○\s*\([^,)]*,\s*(\d{1,2})(?:~(\d{1,2}))?일\)\s*(.+)$")


# 서술문 하늘상태 표현 — 앞에 오는 것이 우선함
SKY_WORDS = ("흐리", "구름많", "구름 많", "대체로 맑", "맑")


SKY_CANON = {"흐리": "흐림", "구름많": "구름많음", "구름 많": "구름많음",
             "대체로 맑": "맑음", "맑": "맑음"}


RAIN_WORDS = ("소나기", "빗방울")   # '빗방울' 처럼 약한 표현도 비로 봄 — 우산 여부가 갈림
PARTICLES = ("", "이", "가", "은", "는", "도", "나", "이나", "와", "과", "로", "으로", "을", "를")


def _says(text: str, noun: str) -> bool:
    """«비»·«눈» 이 조사만 붙은 낱말로 나옴 — «대비»·«비교적»·«비슷» 의 «비» 는 아님."""
    return any(w.startswith(noun) and w[len(noun):] in PARTICLES for w in re.findall(r"[가-힣]+", text))


def _sky_from_line(text: str) -> str | None:
    rain = _says(text, "비") or any(w in text for w in RAIN_WORDS)
    snow = _says(text, "눈") or "눈날림" in text
    base = next((SKY_CANON[w] for w in SKY_WORDS if w in text), None)
    if not (rain or snow):
        return base
    # «비(강원산지 비 또는 눈)» 처럼 섞이면 중기예보와 같은 «비/눈» — 첫눈은 이것으로 눈 예보를 셈
    return f"{base or '흐림'}, {'비/눈' if rain and snow else '눈' if snow else '비'}"


def _line_dates(m: re.Match, ref: dt.date) -> list[dt.date]:
    """줄의 날짜 — «9~10일» 처럼 묶인 줄은 그 사이 모두. 못 읽으면 빈 목록."""
    start = _resolve_date(int(m.group(1)), ref)
    end = _resolve_date(int(m.group(2)), ref) if m.group(2) else start
    if start is None or end is None:
        return []
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]


def lines_for_dates(lines: list[str], ref: dt.date,
                    window: set[dt.date]) -> list[str]:
    """window 날짜의 줄과, 날짜 없는 기간 전체 서술(□ 종합, ○ (기온) 등)만 남김."""
    out: list[str] = []
    for line in lines:
        m = DAILY_LINE_RE.match(line)
        if not m:
            out.append(line)
            continue
        dates = _line_dates(m, ref)
        if not dates or window.intersection(dates):
            out.append(line)
    return out


def daily_sky(lines: list[str], ref: dt.date) -> dict[dt.date, str]:
    """날짜별 하늘상태 — 통보문 표에는 기온·파고만 있어 서술문에서 읽음."""
    out: dict[dt.date, str] = {}
    for line in lines:
        m = DAILY_LINE_RE.match(line)
        if not m or not (sky := _sky_from_line(m.group(3))):
            continue
        for date in _line_dates(m, ref):
            out[date] = sky
    return out


def _temp_table(soup) -> tuple[list[str], dict[str, list[str]]]:
    """(머리 행, {'최저기온'·'최고기온': 행}). 표가 없으면 빈 머리 행."""
    rows: dict[str, list[str]] = {}
    for tbl in soup.select("table"):
        header = [c.get_text(" ", strip=True) for c in tbl.select("tr")[0].find_all(["th", "td"])]
        if not header or "예보요소" not in header[0]:
            continue
        for tr in tbl.select("tr")[1:]:
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if cells and ("최저기온" in cells[0] or "최고기온" in cells[0]):
                rows[cells[0][:4]] = cells
        return header, rows
    return [], {}


def _column_dates(header: list[str], ref: dt.date) -> dict[int, dt.date]:
    col_dates: dict[int, dt.date] = {}
    for idx, label in enumerate(header):
        if idx == 0 or "평년" in label or "어제" in label:
            continue
        m = DOM_RE.search(label)
        if not m:
            continue
        date = _resolve_date(int(m.group(1)), ref)
        if date:
            col_dates[idx] = date
    return col_dates


def _temperatures(col_dates: dict[int, dt.date], rows: dict[str, list[str]]) -> dict[dt.date, ScrapedDay]:
    days: dict[dt.date, ScrapedDay] = {}
    for idx, date in col_dates.items():
        lo_hi = {}
        for key, cells in (("min", rows["최저기온"]), ("max", rows["최고기온"])):
            if idx >= len(cells):
                continue
            m = RANGE_RE.search(cells[idx])
            if m:
                lo_hi[key] = (float(m.group(1)), float(m.group(2)))
        if not lo_hi:
            continue
        day = ScrapedDay(date=date, source="통보문")
        if "min" in lo_hi:
            day.tmin_lo, day.tmin_hi = lo_hi["min"]
        if "max" in lo_hi:
            day.tmax_lo, day.tmax_hi = lo_hi["max"]
        days[date] = day
    return days


def fetch_notice(now: dt.datetime, region: Region = NATIONWIDE) -> tuple[dict[dt.date, ScrapedDay], Narrative]:
    url = f"{NOTICE_URL}?stnId={region.notice_stn}"
    soup = _get_soup(url)
    issued = _issued_at(soup)
    ref = (issued or now).date()

    header, rows = _temp_table(soup)
    if not header or "최저기온" not in rows or "최고기온" not in rows:
        raise ScrapeError(f"{url} 에서 기온 표를 찾지 못했습니다 (페이지 구조 변경 의심)")

    days = _temperatures(_column_dates(header, ref), rows)
    if not days:
        raise ScrapeError(f"{url} 기온 표에서 날짜를 하나도 읽지 못했습니다")

    lines = _narrative_lines(soup)
    for date, sky in daily_sky(lines, ref).items():
        if date in days and not days[date].sky:
            days[date].sky = sky
    title = "기상청 예보 통보문" if region is NATIONWIDE else f"기상청 예보 통보문 ({region.label})"
    return days, Narrative(title, url, issued, lines)
