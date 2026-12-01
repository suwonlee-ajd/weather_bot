"""날씨누리 분포도가 읽는 격자 자료(Zarr v2) — 필요한 배열 조각만 받아 풂.

중기예보 페이지는 2026-11 개편 뒤 도시별 표 없이 이 격자를 지도로 그림. zarr 패키지 없이
.zmetadata 와 조각(chunk) 파일만 읽음 — 조각마다 blosc 로 눌린 C 순서 배열 하나.
URL 에 발표 시각이 들어 있어 내용이 바뀌지 않음 — 멘션이 지역마다 다시 받지 않게 캐싱 처리.
"""
from __future__ import annotations

import logging

import numcodecs
import numpy as np
import requests
from requests.adapters import HTTPAdapter

from src.common.cache import get_or_set
from src.kma.page import _get

log = logging.getLogger(__name__)

TTL_SEC = 3600            # 멘션 예보 캐시(1시간)와 같게 — 길게 들고 있어도 다시 쓰일 일이 드물고 메모리만 소모
MISSING_TTL_SEC = 300     # 아직 안 올라온 발표분은 잠깐만 기억
ERROR_TTL_SEC = 60
MAX_SNAP_KM = 15.0        # 도시에서 이보다 먼 칸밖에 없으면 그 도시는 뺌

# 조각 수십 개를 여러 스레드가 받음 — 연결을 다시 맺지 않게 하나를 같이 씀. 쿠키·인증 없이 GET 만 하고
# 연결 풀(urllib3)은 스레드에 안전함. 풀은 중기예보 작업 스레드(4)와 부른 쪽 스레드들이 같이 써도 남게
_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_maxsize=16))


# 메타데이터가 고르는 압축 방식은 바이트만 내놓는 것만 — numcodecs 의 pickle 등은 객체를 되살리며 코드를
# 실행할 수 있어, 서버가 바뀌거나 뚫려도 봇 서버(.env 비밀값)까지 번지지 않게 막음
ALLOWED_CODECS = frozenset({"blosc", "zstd", "lz4", "zlib", "gzip"})
ALLOWED_KINDS = frozenset("fiu")   # 실수·정수만 — 글자·객체 배열은 받지 않음


class _Missing(Exception):
    pass


def _check(name: str, info: dict) -> None:
    """허용 목록 밖이면 ValueError — 중기예보 쪽에서 격자 오류(ScrapeError)로 바뀌어 통보문 구간은 살림."""
    codec = (info.get("compressor") or {}).get("id")
    if codec is not None and codec not in ALLOWED_CODECS:
        raise ValueError(f"{name}: 허용하지 않는 압축 방식 {codec!r}")
    if info.get("filters"):
        raise ValueError(f"{name}: 필터가 걸린 배열은 읽지 않음 {info['filters']}")
    try:
        kind = np.dtype(info["dtype"]).kind
    except TypeError as exc:
        raise ValueError(f"{name}: 읽을 수 없는 자료형 {info['dtype']!r}") from exc
    if kind not in ALLOWED_KINDS:
        raise ValueError(f"{name}: 허용하지 않는 자료형 {info['dtype']!r}")


class GridStore:
    """조각 URL 이 '<store>/<변수>/<i.j.k>' 인 Zarr v2 묶음 하나."""

    def __init__(self, url: str, metadata: dict) -> None:
        self.url = url
        self.meta = metadata

    def attrs(self, name: str) -> dict:
        return self.meta.get(f"{name}/.zattrs", {})

    def read(self, name: str, t: int | None = None) -> np.ndarray:
        """t 를 주면 첫 축(시간)의 그 조각, 없으면 배열 전체. 나머지 축은 한 조각에 통째로 든 것만."""
        info = self.meta[f"{name}/.zarray"]
        _check(name, info)
        chunks, shape = info["chunks"], info["shape"]
        # 시간 번호를 조각 번호로 바로 쓰므로 시간 축은 한 칸씩, 나머지 축은 한 조각에 통째로 든 것만
        whole = chunks[1:] == shape[1:] and chunks[0] == 1 if t is not None else chunks == shape
        if not whole:
            raise ValueError(f"{name}: 이 조각 모양은 읽지 않음 {chunks} / {shape}")
        key = info.get("dimension_separator", ".").join(map(str, [t or 0] + [0] * (len(shape) - 1)))
        url = f"{self.url}/{name}/{key}"
        arr = get_or_set(("grid-chunk", url), TTL_SEC, lambda: _decode(url, info),
                         errors=(requests.RequestException,), error_ttl=ERROR_TTL_SEC)
        return arr[0] if t is not None else arr


def _decode(url: str, info: dict) -> np.ndarray:
    resp = _get(url, session=_SESSION, missing_ok=True)
    if resp is None:
        # Zarr v2 는 모두 fill_value 인 조각을 올리지 않기도 함 — 없는 조각은 오류가 아니라 빈 값
        fill = info.get("fill_value")
        arr = np.full(info["chunks"], np.nan if fill == "NaN" else (fill or 0), dtype=info["dtype"])
    else:
        raw = resp.content
        if info.get("compressor"):
            # 타입 정보상 decode 는 None 도 돌려줄 수 있음 — 그러면 격자 모양 오류로 다룸(ScrapeError 로 바뀜)
            decoded = numcodecs.get_codec(info["compressor"]).decode(raw)
            if decoded is None:
                raise ValueError(f"{url}: 압축을 풀지 못했습니다")
            raw = decoded
        arr = np.frombuffer(raw, dtype=info["dtype"]).reshape(info["chunks"])
    arr.setflags(write=False)
    return arr


def _metadata(url: str) -> dict:
    resp = _get(f"{url}/.zmetadata", session=_SESSION, missing_ok=True)
    if resp is None:
        raise _Missing(url)
    return resp.json()["metadata"]


def open_store(url: str) -> GridStore | None:
    """없으면(404) None — 아직 안 올라온 발표 시각을 찾을 때 씀."""
    try:
        meta = get_or_set(("grid-meta", url), TTL_SEC, lambda: _metadata(url),
                          errors=(_Missing,), error_ttl=MISSING_TTL_SEC)
    except _Missing:
        return None
    return GridStore(url, meta)


def nearest_cells(lat: np.ndarray, lon: np.ndarray, valid: np.ndarray,
                  points: dict[str, tuple[float, float]]) -> dict[str, tuple[int, int]]:
    """이름 → 가장 가까운 값 있는 격자 칸. 해안 도시가 바다 칸(NaN)에 걸리지 않게 valid 안에서만 고름."""
    out: dict[str, tuple[int, int]] = {}
    for name, (plat, plon) in points.items():
        dist = np.hypot(lat - plat, (lon - plon) * np.cos(np.radians(plat))) * 111.0
        dist = np.where(valid, dist, np.inf)
        idx = np.unravel_index(int(np.argmin(dist)), dist.shape)
        if dist[idx] <= MAX_SNAP_KM:
            out[name] = (int(idx[0]), int(idx[1]))
        else:
            log.warning("격자에서 %s 근처 칸을 찾지 못함 (가장 가까운 칸 %.0fkm)", name, dist[idx])
    return out
