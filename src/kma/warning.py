"""기상특보 — 발효현황과 발표기준. 둘 다 날씨누리 HTML 이라 서비스 키 없이 받음(robots.txt 허용).

발효현황  «기상특보» 화면이 불러 그리는 조각. 표(#current-warnings) 한 줄이 특보 하나:
          특보 · 수준(경보/주의보/예비) · 해당지역 · 발표시각 · 발효시각 · 해제예고
발표기준  «기상특보 발표기준» 화면의 표 둘(호우·대설·태풍 등 / 폭염·열대야). 드물게 바뀜 — 주간 게시마다 다시 받아
          DATA_DIR/cache/warning-criteria.json 과 견주고 바뀌었으면 덮어씀. 못 받으면 남긴 것을 씀
"""
from __future__ import annotations

from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup

from src.common.store import refreshed
from src.kma.page import BASE, ScrapeError, _get_soup

URL = f"{BASE}/w/wnuri-fct2021/weather/warning.do"
CRITERIA_URL = f"{BASE}/w/forecast/guide/standard.do"
SOURCE = "기상청 기상특보 발효현황"
TIMEOUT_SEC = 10.0

# 종류 → 수준 → 기준 원문. «대설» → {«주의보»: «24시간 동안 내려 쌓인 눈의 양이 5cm 이상 예상될 때», «경보»: …}
Criteria = dict[str, dict[str, str]]


@dataclass(frozen=True)
class Alert:
    kind: str       # 대설
    level: str      # 경보 · 주의보 · 예비
    region: str     # 강원도(고성군산지,인제군산지)
    starts: str     # 발효시각 — 예비특보는 «2026-12-09 오전(06~12시)» 처럼 때만 예고됨


def parse(soup: BeautifulSoup) -> list[Alert]:
    table = soup.select_one("table#current-warnings")
    if table is None:
        raise ScrapeError("기상청 특보 발효현황 표를 찾지 못했습니다 (형식 변경 의심)")
    alerts = []
    for tr in table.select("tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) >= 5:                 # 특보가 없는 날의 안내 줄은 칸이 모자람
            alerts.append(Alert(*cells[:3], cells[4]))
    return alerts


def fetch(timeout: float = TIMEOUT_SEC) -> list[Alert]:
    return parse(_get_soup(URL, timeout=timeout))


def parse_criteria(soup: BeautifulSoup) -> Criteria:
    """머리줄(종류 · 주의보 · 경보 · 중대경보)로 칸을 읽음 — 수준이 늘거나 줄어도 따라감. 빈 칸·«-» 는 그 수준이 없음."""
    criteria: Criteria = {}
    for table in soup.select("table"):
        levels = [th.get_text(strip=True) for th in table.select("thead th")][1:]
        for tr in table.select("tbody tr"):
            cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
            texts = {level: text for level, text in zip(levels, cells[1:], strict=False) if text not in ("", "-")}
            if texts:
                criteria[cells[0]] = texts
    if not criteria:
        raise ScrapeError("기상청 특보 발표기준 표를 찾지 못했습니다 (형식 변경 의심)")
    return criteria


def criteria(timeout: float = TIMEOUT_SEC) -> Criteria | None:
    """늘 다시 받아 남긴 것과 견줌(바뀌면 덮어쓰고 로그). 못 받으면 남긴 것, 그것도 없으면 None."""
    return refreshed("warning-criteria", lambda: parse_criteria(_get_soup(CRITERIA_URL, timeout=timeout)),
                     errors=(requests.RequestException, ScrapeError))
