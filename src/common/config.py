"""환경변수 기반 설정."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
UTC = ZoneInfo("UTC")

UA = "weather-bot/1.0 (+Slack bot)"


def _env(key: str, default: str | None = None, *, required: bool = False) -> str:
    val = (os.environ.get(key, default) or "").strip()     # 값 끝의 공백·CR(윈도에서 고친 .env)은 값이 아님
    if required and not val:
        raise RuntimeError(f"환경변수 {key} 가 필요합니다.")
    return val


def weather_channel(*, required: bool = True) -> str:
    """날씨 게시 채널 — 주간 게시와 매일 특보 게시가 같이 씀.
    옛 이름(SLACK_WEEKLY_CHANNEL, 그 전 SLACK_CHANNEL_ID)만 있는 .env 가 월요일에 조용히 멈추지 않게 그것도 받음."""
    # shortcut: 옛 이름 호환, 서버·Mac .env 를 모두 SLACK_WEATHER_CHANNEL 로 바꾸면 지움
    if not os.environ.get("SLACK_WEATHER_CHANNEL"):
        for old in ("SLACK_WEEKLY_CHANNEL", "SLACK_CHANNEL_ID"):
            if value := _env(old):
                logging.getLogger(__name__).warning("%s 는 SLACK_WEATHER_CHANNEL 로 바뀌었습니다 — .env 를 고쳐 주세요", old)
                return value
    return _env("SLACK_WEATHER_CHANNEL", required=required)


@dataclass(frozen=True)
class Config:
    slack_bot_token: str = field(default_factory=lambda: _env("SLACK_BOT_TOKEN", required=True))
    slack_channel_id: str = field(default_factory=weather_channel)

    region: str = field(default_factory=lambda: _env("REGION", "전국"))
    # 비우면 지역의 정식 이름(예: "부산·울산·경남")
    area_label: str = field(default_factory=lambda: _env("AREA_LABEL", ""))

    # gemini: 무료 티어로 충분(검색 없이 글쓰기만) / claude: 선불 크레딧 필요 / none: 규칙 기반
    writer: str = field(default_factory=lambda: _env("WRITER", "none"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash"))
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-opus-5"))

    data_dir: str = field(default_factory=lambda: _env("DATA_DIR", "data"))

    post_at: str = field(default_factory=lambda: _env("POST_AT", "08:00"))  # KST, 빈 값이면 즉시
    dry_run: bool = field(default_factory=lambda: _env("DRY_RUN", "false").lower() == "true")
