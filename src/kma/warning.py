"""기상특보 — 발효현황과 발표기준. 둘 다 날씨누리 HTML 이라 서비스 키 없이 받음(robots.txt 허용).

발효현황  «기상특보» 화면이 불러 그리는 조각. 표(#current-warnings) 한 줄이 특보 하나:
          특보 · 수준(경보/주의보/예비) · 해당지역 · 발표시각 · 발효시각 · 해제예고
발표기준  «기상특보 발표기준» 화면의 표 둘(호우·대설·태풍 등 / 폭염·열대야). 드물게 바뀜 — 주간 게시마다 다시 받아
          DATA_DIR/cache/warning-criteria.json 과 견주고 바뀌었으면 덮어씀. 못 받은 주는 그대로 둠
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

import requests
from bs4 import BeautifulSoup

from src.common.cache import get_or_set
from src.common.store import refreshed
from src.common.text import bold, short_date, short_day_label
from src.kma.page import BASE, ScrapeError, _get_soup
from src.kma.regions import Region, region_by_key

URL = f"{BASE}/w/wnuri-fct2021/weather/warning.do"
CRITERIA_URL = f"{BASE}/w/forecast/guide/standard.do"
SOURCE = "기상청 기상특보 발효현황"
TIMEOUT_SEC = 10.0
NOTE_TIMEOUT_SEC = 5.0       # 날씨 답 끝 한 줄은 짧게 — 답마다 보므로 느리면 날씨 답이 늦어짐
CURRENT_TTL_SEC = 300        # 특보는 수시로 바뀜 — 몰린 멘션만 한 번 받기로 묶음
CURRENT_RETRY_SEC = 60       # 못 받으면 1분 동안 같은 실패 — 멘션마다 다시 받지 않게
ERRORS = (requests.RequestException, ScrapeError)

KINDS = ("강풍", "풍랑", "호우", "대설", "건조", "폭풍해일", "지진해일", "한파", "태풍", "황사", "폭염", "열대야")
# 지역이 바다 구역(«동해중부앞바다(…)») — 이름만 길게 늘어서 따로 묻지 않으면 빼고, 육지 지역으로 거르지 않음
SEA_WARNINGS = ("풍랑",)
# 구역 키 → 특보 지역의 시도 머리(괄호 앞)에 든 말. «경기도(광주시)» 가 광주·전남에 걸리지 않게 머리만 봄
# shortcut: 영서·영동은 강원 전체로 봄 — 시군으로 가르려면 영서·영동 시군 목록이 필요(covered 도 함께 바꿈)
_PROVINCES = {
    "수도권": ("서울", "인천", "경기", "서해5도"),
    "강원": ("강원",),
    "영서": ("강원",),
    "영동": ("강원",),
    "충남": ("충청남", "충남", "대전", "세종"),
    "충북": ("충청북", "충북"),
    "전남": ("전라남", "전남", "광주", "흑산도", "거문도"),     # 섬 구역은 시도 없이 나오기도 함
    "전북": ("전라북", "전북"),
    "경남": ("경상남", "경남", "부산", "울산"),
    "경북": ("경상북", "경북", "대구", "울릉도"),
    "제주": ("제주", "추자도"),
}
# 지역 칸 하나에 시도 여럿 — «강원도(화천군,인제군평지),경상북도(봉화군산지)»
_PART_RE = re.compile(r"[^,()]+(?:\([^)]*\))?")
SHOWN_PLACES = 3             # 글에 시도마다 보일 시군 수 — 넘으면 «외 N곳»(사용자 결정, 섬 구역도 같음)
# 글에 쓸 시도 줄임말 — 이 밖의 머리(울릉도.독도 · 서해5도 · 추자도 같은 섬 구역)는 그대로
_SHORT = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남",
          "경북", "경남", "제주", "전남광주")
_SUFFIX_RE = re.compile(r"(통합특별시|특별자치도|특별자치시|특별시|광역시|통합시|도)$")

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
    """늘 새로 받음 — 주간 게시. 멘션은 몇 분 다시 쓰는 current()."""
    return parse(_get_soup(URL, timeout=timeout))


def current(now: dt.datetime, timeout: float = TIMEOUT_SEC) -> tuple[dt.datetime, list[Alert]]:
    """(받은 시각, 특보). 몇 분은 받은 것을 다시 씀 — 멘션이 몰려도 한 번. 받은 시각은 처음 부른 쪽의 now.
    캐시는 timeout 마다 — 날씨 답 한 줄(5초)의 실패가 특보 답(10초)까지 1분 동안 막지 않게."""
    return get_or_set(("warning-current", timeout), CURRENT_TTL_SEC, lambda: (now, fetch(timeout)),
                      errors=ERRORS, error_ttl=CURRENT_RETRY_SEC)


def stamp(at: dt.datetime) -> str:
    """«12/8 09:30 기준» — 특보를 받은 시각."""
    return f"{short_date(at.date())} {at:%H:%M} 기준"


def covered(region: Region) -> Region:
    """특보를 보여줄 구역 — 영서·영동은 강원 전체로 거르므로(위 shortcut) 이름도 강원으로."""
    return region_by_key("강원") if region.key in ("영서", "영동") else region


def in_region(alerts: Iterable[Alert], key: str) -> list[Alert]:
    """구역(regions 키)에 걸린 특보만, 지역 칸도 그 구역 시도만 남김. 표에 없는 키(전국)는 그대로."""
    words = _PROVINCES.get(key)
    return list(alerts) if words is None else _within(alerts, words)


def in_province(alerts: Iterable[Alert], name: str) -> list[Alert]:
    """시도 이름(«서울특별시», «전남광주통합특별시») 의 특보만 — 구역(서울·인천·경기)보다 좁게.
    shortcut: 시도 없이 나오는 섬 구역(서해5도·울릉도 등)은 빠짐 — 섬 동네까지 보려면 시도마다 섬을 붙여야 함."""
    return _within(alerts, tuple(w for words in _PROVINCES.values() for w in words if w in name))


def provinces(alerts: Iterable[Alert]) -> list[str]:
    """지역 칸의 시도 머리(«강원도», «전남광주통합시»)를 나온 차례대로."""
    return list(dict.fromkeys(p.split("(")[0].strip() for a in alerts for p in _PART_RE.findall(a.region)))


def _within(alerts: Iterable[Alert], words: tuple[str, ...]) -> list[Alert]:
    """지역 칸의 시도 머리에 words 가 든 것만, 지역 칸도 그 시도만 남김."""
    kept = []
    for a in alerts:
        parts = [p.strip() for p in _PART_RE.findall(a.region) if any(w in p.split("(")[0] for w in words)]
        if parts:
            kept.append(replace(a, region=",".join(parts)))
    return kept


def grouped(alerts: Iterable[Alert]) -> dict[str, dict[str, list[str]]]:
    """종류 → 수준(경보 · 주의보 · 예비특보) → 지역, 받은 순서대로. 지역은 시도마다 한 항목 — 여러 줄에 나뉜 같은 시도의
    시군은 합치고, 한 줄에 이어진 시도 여럿은 나눔. 예비특보는 예고된 때마다 묶어 그 첫 지역 앞에 때를 붙임."""
    # 종류 → 수준 → 때(예비특보만) → 시도(줄임말 — «강원도»·«강원특별자치도» 가 한 항목) → 괄호 안(«» 이면 시도 전체)
    tree: dict[str, dict[str, dict[str, dict[str, list[str]]]]] = {}
    for a in alerts:
        level, when = ("예비특보", when_label(a.starts)) if a.level == "예비" else (a.level, "")
        places = tree.setdefault(a.kind, {}).setdefault(level, {}).setdefault(when, {})
        for part in _PART_RE.findall(a.region):
            head, _, inner = part.strip().partition("(")
            places.setdefault(short_province(head.strip()), []).append(inner.rstrip(")"))
    return {kind: {level: [item for when, places in whens.items() for item in _places(when, places)]
                   for level, whens in levels.items()} for kind, levels in tree.items()}


def _places(when: str, places: dict[str, list[str]]) -> list[str]:
    """시도마다 «강원(고성군산지,홍천군산지)» — 시군은 SHOWN_PLACES 곳까지, 넘으면 «외 N곳». 시도 전체가 걸린 줄이 있으면
    머리만. 때가 있으면 첫 지역 앞에."""
    items = []
    for head, inners in places.items():
        towns = list(dict.fromkeys(x for i in inners for x in i.split(",")))
        rest = len(towns) - SHOWN_PLACES
        inside = ",".join(towns[:SHOWN_PLACES]) + (f" 외 {rest}곳" if rest > 0 else "")
        items.append(head if "" in inners else f"{head}({inside})")
    if when:
        items[0] = f"{when} {items[0]}"
    return items


def short_province(head: str) -> str:
    """«강원도» → «강원», «경상북도» → «경북», «전남광주통합시» → «전남광주». 줄임말 표에 없으면(섬 구역) 그대로."""
    name = _SUFFIX_RE.sub("", head)
    if len(name) == 3 and name[1] in "상라청":      # 경상북 → 경북 · 전라남 → 전남 · 충청북 → 충북
        name = name[0] + name[2]
    return name if name in _SHORT else head


def when_label(text: str) -> str:
    """«2026-12-09 오전(06~12시)» → «*12/9(수) 오전(06~12시)*». 읽지 못하면 그대로."""
    try:
        day = dt.date.fromisoformat(text[:10])
    except ValueError:
        return text
    return bold(f"{short_day_label(day)} {text[10:].strip()}".strip())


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


def criteria(timeout: float = TIMEOUT_SEC) -> None:
    """늘 다시 받아 남긴 것과 견줌(바뀌면 덮어쓰고 로그). 못 받으면 그대로 둠."""
    refreshed("warning-criteria", lambda: parse_criteria(_get_soup(CRITERIA_URL, timeout=timeout)), errors=ERRORS)
