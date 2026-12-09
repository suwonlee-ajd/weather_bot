"""디스크 캐시 — DATA_DIR/cache 에 JSON 으로 남김.

kept      한 번 나오면 바뀌지 않는 자료(웨더아이 연간 예상표) — 있으면 다시 받지 않음
refreshed 드물게 바뀌는 자료(기상청 특보 발표기준) — 늘 다시 받아 견주고, 못 받으면 남긴 것
"""
from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)


def cache_dir() -> Path:
    """DATA_DIR(기본 저장소의 data/) 아래 cache/.

    Config 를 거치지 않음 — 자료 패키지는 설정을 받지 않고, Config 는 슬랙 토큰을 요구함. 이름·기본값은 config.py 와 같게.
    """
    root = Path(os.environ.get("DATA_DIR") or "data").expanduser()
    if not root.is_absolute():
        root = Path(__file__).resolve().parents[2] / root     # src/common/store.py → 저장소
    return root / "cache"


def kept[T](name: str, produce: Callable[[], T | None], *, dump: Callable[[T], dict],
            load: Callable[[dict], T]) -> T | None:
    """cache/{name}.json 이 있으면 읽고, 없으면 produce 로 만들어 남김.

    None(아직 없음)과 예외는 남기지 않음 — 다음 실행이 다시 받음.
    """
    path = cache_dir() / f"{name}.json"
    try:
        value = load(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("디스크 캐시를 읽지 못해 다시 받습니다 — %s: %s", path, exc)
    else:
        log.info("디스크 캐시 사용 — %s", path)
        return value
    value = produce()
    if value is not None:
        _write(path, dump(value))
    return value


def refreshed(name: str, produce: Callable[[], dict], *, errors: tuple[type[Exception], ...]) -> dict | None:
    """새로 받아 cache/{name}.json 과 견주고 바뀌었으면 덮어씀 — 바뀐 항목은 로그로. errors 로 못 받으면 남긴 것(없으면 None)."""
    path = cache_dir() / f"{name}.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        old = None
    except (OSError, ValueError) as exc:
        log.warning("디스크 캐시를 읽지 못했습니다 — %s: %s", path, exc)
        old = None
    try:
        new = produce()
    except errors as exc:
        log.warning("%s 를 받지 못해 %s — %s", name, "남긴 것을 씁니다" if old else "없이 갑니다", exc)
        return old
    if new != old:
        if old:     # 처음 남길 때는 바뀐 것이 아님
            changed = sorted(k for k in new.keys() | old.keys() if new.get(k) != old.get(k))
            log.warning("%s 가 바뀌어 새로 남깁니다 — %s", name, ", ".join(changed))
        _write(path, new)
    return new


def _write(path: Path, data: dict) -> None:
    # 임시 파일에 쓰고 바꿔치기 — 멘션 봇과 주간 게시가 함께 돌아도 반쯤 쓴 파일을 읽지 않게
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log.warning("디스크 캐시를 남기지 못했습니다 — %s: %s", path, exc)
        return
    log.info("디스크 캐시 저장 — %s", path)
