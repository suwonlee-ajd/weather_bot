"""환경변수 기반 설정."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
UTC = ZoneInfo("UTC")

UA = "weather-bot/1.0 (+Slack bot)"


def _env(key: str, default: str | None = None, *, required: bool = False) -> str:
    val = os.environ.get(key, default)
    if required and not val:
        raise RuntimeError(f"환경변수 {key} 가 필요합니다.")
    return val or ""


@dataclass(frozen=True)
class Config:
    slack_bot_token: str = field(default_factory=lambda: _env("SLACK_BOT_TOKEN", required=True))
    slack_channel_id: str = field(default_factory=lambda: _env("SLACK_CHANNEL_ID", required=True))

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
