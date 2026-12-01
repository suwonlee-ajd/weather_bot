"""더위 지도의 도시 — 중기예보 전국 41곳(kma.regions). 좌표는 places.

라벨 방향은 먼저 해 볼 자리만 — 겹치면 지도가 다른 자리를 찾거나 라벨을 뺌(heat.map).
"""
from __future__ import annotations

from src.kma.regions import NATIONWIDE_CITIES
from src.season.places import Spot, spot

# 기본은 오른쪽(r). 점이 붙은 수도권·전라·경남에서 이웃을 피하는 쪽 — 모두 r 부터 찾으면 붙는 라벨이 한 곳 줆
SIDE: dict[str, str] = {
    "파주": "t", "인천": "l", "수원": "l", "평택": "b", "홍성": "l", "춘천": "t", "강릉": "t",
    "세종": "l", "군산": "l", "고창": "l", "나주": "l", "목포": "l", "순천": "l", "여수": "b",
    "창원": "t", "진주": "l", "거창": "l", "대구": "l", "제주": "t", "울릉도": "l",
}

NAMES = NATIONWIDE_CITIES

SPOTS: dict[str, Spot] = {name: spot(name, SIDE.get(name, "r")) for name in NAMES}
