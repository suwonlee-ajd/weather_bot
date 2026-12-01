"""날씨누리 분포도가 읽는 격자 자료(Zarr v2) — 필요한 배열 조각만 받아 풂.

중기예보 페이지는 2026-11 개편 뒤 도시별 표 없이 이 격자를 지도로 그림. zarr 패키지 없이
.zmetadata 와 조각(chunk) 파일만 읽음 — 조각마다 blosc 로 눌린 C 순서 배열 하나.
"""
from __future__ import annotations

import logging
import threading
from functools import lru_cache

import numcodecs
import numpy as np
import requests

from src.common.config import UA

log = logging.getLogger(__name__)

_LOCAL = threading.local()


def _session() -> requests.Session:
    # 조각 수십 개를 받음 — 연결을 다시 맺지 않게 스레드별로 하나
    s = getattr(_LOCAL, "session", None)
    if s is None:
        s = _LOCAL.session = requests.Session()
        s.headers["User-Agent"] = UA
    return s


class GridStore:
    """조각 URL 이 '<store>/<변수>/<i.j.k>' 인 Zarr v2 묶음 하나."""

    def __init__(self, url: str, metadata: dict) -> None:
        self.url = url
        self.meta = metadata

    def attrs(self, name: str) -> dict:
        return self.meta.get(f"{name}/.zattrs", {})

    def shape(self, name: str) -> list[int]:
        return self.meta[f"{name}/.zarray"]["shape"]

    def read(self, name: str, *lead: int) -> np.ndarray:
        """앞 축 번호(시간 등)를 주면 그 조각, 없으면 첫 조각. 나머지 축은 한 조각에 통째로 든 것만 받음."""
        info = self.meta[f"{name}/.zarray"]
        chunks, shape = info["chunks"], info["shape"]
        if any(c != s for c, s in zip(chunks[len(lead):], shape[len(lead):], strict=True)):
            raise ValueError(f"{name}: 뒤쪽 축이 여러 조각으로 나뉜 배열은 읽지 않음 {chunks} / {shape}")
        sep = info.get("dimension_separator", ".")
        key = sep.join(str(i) for i in (*lead, *([0] * (len(shape) - len(lead)))))
        arr = _chunk(f"{self.url}/{name}/{key}", _codec_key(info["compressor"]), info["dtype"], tuple(chunks))
        return arr[(0,) * len(lead)] if lead else arr


def _codec_key(compressor: dict | None) -> tuple:
    return tuple(sorted((compressor or {}).items()))


@lru_cache(maxsize=192)
def _chunk(url: str, codec: tuple, dtype: str, chunks: tuple[int, ...]) -> np.ndarray:
    # 발표 시각이 URL 에 들어 있어 묵은 값이 남을 일이 없음 — 멘션 봇이 지역마다 다시 받지 않게 둠
    resp = _session().get(url, timeout=25)
    resp.raise_for_status()
    raw = numcodecs.get_codec(dict(codec)).decode(resp.content) if codec else resp.content
    arr = np.frombuffer(raw, dtype=dtype).reshape(chunks)
    arr.setflags(write=False)
    return arr


def open_store(url: str) -> GridStore | None:
    """없으면(404) None — 아직 안 올라온 발표 시각을 찾을 때 씀."""
    resp = _session().get(f"{url}/.zmetadata", timeout=25)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return GridStore(url, resp.json()["metadata"])


def nearest_cells(lat: np.ndarray, lon: np.ndarray, valid: np.ndarray,
                  points: dict[str, tuple[float, float]], max_km: float = 15.0) -> dict[str, tuple[int, int]]:
    """이름 → 가장 가까운 값 있는 격자 칸. 해안 도시가 바다 칸(NaN)에 걸리지 않게 valid 안에서만 고름."""
    out: dict[str, tuple[int, int]] = {}
    for name, (plat, plon) in points.items():
        dist = np.hypot(lat - plat, (lon - plon) * np.cos(np.radians(plat))) * 111.0
        dist = np.where(valid, dist, np.inf)
        idx = np.unravel_index(int(np.argmin(dist)), dist.shape)
        if dist[idx] <= max_km:
            out[name] = (int(idx[0]), int(idx[1]))
        else:
            log.warning("격자에서 %s 근처 칸을 찾지 못함 (가장 가까운 칸 %.0fkm)", name, dist[idx])
    return out
