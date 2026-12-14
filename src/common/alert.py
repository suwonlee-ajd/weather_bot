"""배치·멘션 봇 실패 알림 — systemd OnFailure= 가 부름 (deploy/weather-alert@.service).

주간 게시가 실패해도 로그에만 남아 아무도 몰랐던 일(2026-11-30)을 막음. 받는 곳은 SLACK_ALERT_CHANNEL —
채널 ID(C…)면 그 채널, 사용자 ID(U…)면 봇이 DM 으로 보냄. 비우면 보내지 않음.
Python 밖에서 죽은 경우(venv 없음 · 시간 초과)도 잡으려 systemd 쪽에서 부르고, 그 회차 로그는 journal 에서 읽음.

    python -m src.common.alert weather-weekly.service     # 손으로 시험할 때
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys

from src.common.logsetup import setup

log = logging.getLogger(__name__)

LABELS = {"weather-weekly.service": "주간 날씨 게시", "weather-cleanup.service": "산출물·로그 정리",
          "weather-mention.service": "멘션 봇", "weather-warning.service": "매일 특보 게시"}
MAX_LINES = 15
MAX_CHARS = 2500   # 슬랙 한 메시지에서 읽힐 만큼만
PICK = ("ERROR", "CRITICAL", "WARNING", "Traceback", "Error")


def journal_lines(unit: str, invocation: str | None) -> tuple[list[str], str | None]:
    """(그 회차 로그, 읽은 명령). 회차 ID 가 없으면 그 유닛의 최근 줄. 못 읽으면 ([], None).

    프로그램이 찍은 줄은 _SYSTEMD_INVOCATION_ID, systemd 가 남긴 시작·종료 줄은 user 유닛이면 USER_INVOCATION_ID ·
    system 유닛이면 INVOCATION_ID 에 회차가 듦 — '+' 로 둘 다(OR) 받음.
    """
    inv = invocation
    queries = ([("journalctl --user", [f"_SYSTEMD_INVOCATION_ID={inv}", "+", f"USER_INVOCATION_ID={inv}"]),
                ("journalctl", [f"_SYSTEMD_INVOCATION_ID={inv}", "+", f"INVOCATION_ID={inv}"])]
               if inv else [("journalctl --user", ["-u", unit, "-n", "60"]), ("journalctl", ["-u", unit, "-n", "60"])])
    for reader, match in queries:
        try:
            # -q: 맞는 줄이 없을 때 찍는 «-- No entries --» 를 빼야 다음 질의(시스템 로그)로 넘어감
            out = subprocess.run([*reader.split(), "--no-pager", "-q", "-o", "cat", *match],
                                 capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("journalctl 실패: %s", exc)
            continue
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if lines:
            return lines, reader
    return [], None


def build_message(unit: str, result: str, status: str, lines: list[str], host: str,
                  reader: str | None = "journalctl --user") -> str:
    """오류·경고 줄을 먼저, 마지막 트레이스백은 끝까지(예외 줄에 Error 가 없을 수 있음), 없으면 마지막 줄들.
    너무 길면 뒤쪽(나중 줄)을 남김."""
    tb = next((i for i in range(len(lines) - 1, -1, -1) if "Traceback" in lines[i]), len(lines))
    picked = [ln for ln in lines[:tb] if any(k in ln for k in PICK)] + lines[tb:] or lines
    excerpt = "\n".join(picked[-MAX_LINES:])[-MAX_CHARS:] or "(로그를 읽지 못했습니다)"
    # 슬랙은 코드 블록 안에서도 <…> 를 링크·멘션으로 읽음 — 로그에 찍힌 <!here> 가 사람을 부르지 않게
    excerpt = excerpt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    short = unit.removesuffix(".service")
    detail = ", ".join(x for x in (result, f"상태 {status}" if status else "") if x)
    hint = (f"`{reader} -u {short} --since today`" if reader
            else f"`journalctl --user -u {short} --since today` (시스템 유닛이면 `sudo journalctl -u {short}`)")
    return (f":rotating_light: *{LABELS.get(unit, unit)} 실패* — `{unit}`"
            f"{f' ({detail})' if detail else ''} · {host}\n"
            f"```\n{excerpt}\n```\n"
            f"자세히: {hint}")


def send(channel: str, text: str, token: str) -> None:
    from slack_sdk import WebClient

    WebClient(token=token).chat_postMessage(channel=channel, text=text, unfurl_links=False)


def main(argv: list[str] | None = None) -> int:
    setup("weather-alert")
    args = sys.argv[1:] if argv is None else argv
    unit = os.environ.get("MONITOR_UNIT") or (args[0] if args else "")
    if not unit:
        log.error("어느 유닛의 실패인지 모릅니다 — 인자로 유닛 이름을 주세요")
        return 2
    if "." not in unit:          # OnFailure=weather-alert@%N 은 .service 를 뺀 이름을 줌
        unit += ".service"
    channel = os.environ.get("SLACK_ALERT_CHANNEL", "").strip()
    if not channel:
        log.info("SLACK_ALERT_CHANNEL 이 비어 있어 %s 실패 알림을 보내지 않습니다", unit)
        return 0
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not token:
        log.error("SLACK_BOT_TOKEN 이 없어 %s 실패 알림을 보내지 못합니다", unit)
        return 1

    lines, reader = journal_lines(unit, os.environ.get("MONITOR_INVOCATION_ID"))
    text = build_message(unit, os.environ.get("MONITOR_SERVICE_RESULT", ""),
                         os.environ.get("MONITOR_EXIT_STATUS", ""), lines, socket.gethostname(), reader)
    try:
        send(channel, text, token)
    except Exception as exc:   # 알림이 실패해도 더 할 수 있는 일이 없음 — 남기기만
        log.error("실패 알림을 보내지 못했습니다 channel=%s %s: %s", channel, type(exc).__name__, exc)
        return 1
    log.info("실패 알림 보냄 — %s → %s", unit, channel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
