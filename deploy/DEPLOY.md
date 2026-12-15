# 서버 배포

> **배치 방식은 둘.**
>
> | | root 가 있는 서버 | sudo 가 없는 서버 |
> |---|---|---|
> | 경로 | `/opt/weather_bot` | `~/workspace/weather_bot` (유닛이 이 경로로 적혀 있음 — 다른 곳이면 유닛을 고침) |
> | 실행 계정 | 전용 `weather` 계정 | 로그인 계정 |
> | systemd | 시스템 유닛 (§2 · §3) | **`systemd --user`** (§2-A · §3-A) — 켜고 끄는 데 sudo 가 필요 없음 |
> | 파이썬 | `.python-version`, uv 가 받아서 씀 | 같음 |
>
> 유닛 파일은 경로를 `%h/workspace/weather_bot` 으로 적어 두었음. `systemd --user` 에서 `%h` 는
> 등록한 계정의 홈이지만, 시스템 유닛에서는 `User=` 와 무관하게 `/root` 로 풀림 — root 서버는
> §3 의 `sed` 로 `WorkingDirectory` · `EnvironmentFile` · `ExecStart` 의 경로와 `User=` 를 맞춤.

멘션 봇은 **Socket Mode** 라서 인바운드 포트·도메인·TLS·리버스 프록시가 전혀 필요 없음.
나가는 WebSocket 연결 하나뿐이라, 서버에 이미 떠 있는 다른 서비스와 겹치지 않음.

## 1. 슬랙 콘솔 (먼저)

README 의 매니페스트로 앱을 만들었다면 Socket Mode·`app_mention` 이벤트·봇 스코프
(`chat:write` · `files:write` · `app_mentions:read` · `emoji:read`)가 이미 들어 있음.
남은 일은 App-Level Token 하나 — **Basic Information → App-Level Tokens** 에서
`connections:write` 스코프로 만듦(`xapp-...`).

매니페스트 없이 만든 기존 앱에 붙일 때만 아래 표대로 함.

| 위치 | 할 일 |
|---|---|
| Basic Information → App-Level Tokens | `connections:write` 스코프로 토큰 생성 → `xapp-...` |
| Settings → Socket Mode | **Enable Socket Mode** ON |
| OAuth & Permissions → Bot Token Scopes | `chat:write` · `files:write` · `app_mentions:read` · `emoji:read` |
| Features → Event Subscriptions | **Enable Events** ON → Subscribe to bot events 에 `app_mention` |
| Install App | **Reinstall to Workspace** (스코프를 바꿨으므로) |

Socket Mode 가 켜져 있으면 Event Subscriptions 에 **Request URL 입력란이 뜨지 않음.** 정상.

## 2. 서버

```bash
# uv 가 파이썬까지 관리하므로 시스템 파이썬 버전을 맞출 필요가 없음
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh

# -M: 홈을 미리 만들지 않음 — 만들면 /etc/skel 파일이 들어가 clone 이 "not an empty directory" 로 실패함
sudo useradd -r -M -d /opt/weather_bot weather
sudo usermod -aG systemd-journal weather       # 실패 알림(weather-alert@)이 시스템 로그를 읽으려면
sudo git clone <repo> /opt/weather_bot && sudo chown -R weather: /opt/weather_bot
cd /opt/weather_bot

sudo -u weather uv sync --frozen               # uv.lock 그대로 — 로컬과 같은 버전 (모델 extra 는 아래 참고)
sudo -u weather .venv/bin/python -m playwright install chromium
sudo .venv/bin/python -m playwright install-deps chromium   # 시스템 라이브러리 — weather 계정엔 sudo 가 없어 root 로
sudo apt-get install -y fonts-noto-cjk          # 없으면 카드·지도 글자가 □□□ 로 렌더링됨

sudo -u weather cp .env.example .env
sudo -u weather chmod 600 .env
sudo -u weather vi .env                          # SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_WEATHER_CHANNEL
```

> `WRITER=gemini`·`claude` 면 `uv sync` 마다 `--extra gemini`(또는 `claude`)를 함께 줌.
> `uv sync` 는 요청하지 않은 패키지를 지우므로, 빼면 그 패키지가 사라져 규칙 기반 문구로 떨어짐.

> 카드·지도는 Chromium 으로 그리므로 Chromium 과 `fonts-noto-cjk` 가 필요함. 지도 표지 이모지(🍁 🍂 ❄️ 🌸 🥵)는
> 저장소의 SVG(`src/season/assets/noto-emoji/`)를 그대로 그려 `fonts-noto-color-emoji` 는 없어도 됨.

점검:

```bash
sudo -u weather bash -c 'set -a; . .env; set +a; .venv/bin/python -m tests.check_credentials'
```

> 헬스체크는 주간 게시 안에서 돎 — 따로 켤 유닛·타이머가 없음. 게시마다 맨 앞에서 슬랙 · 기상청 접속 · Chromium 을
> 점검함(슬랙·Chromium 은 위 점검과 같은 함수, `src/weekly/health.py`). 슬랙이 실패하면 게시하지 않고 끝내고,
> Chromium 이 실패하면 카드·지도 없이 글과 일기도만 올림. 결과는 `weekly-weather` 로그의 `점검 통과 —` · `점검 실패 —` 줄.

## 2-A. 권한 없는 서버

sudo 가 없으므로 전용 계정도 `/opt` 도 만들지 않음. 로그인 계정의 홈에 두고
그 계정으로 돌림.

```bash
git clone <repo> ~/workspace/weather_bot
cd ~/workspace/weather_bot

uv sync --frozen                                  # .python-version 대로 받음 (모델 extra 는 §2 참고)
cp .env.example .env                              # SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_WEATHER_CHANNEL
.venv/bin/python -m playwright install chromium   # --with-deps 는 sudo 가 필요해 뺌
chmod 600 .env                                    # 토큰이 들어 있음
```

`--with-deps` 없이도 크로뮴이 뜨는지, 한글이 깨지지 않는지 확인함
(`fonts-noto-cjk` 가 이미 깔려 있는 서버라면 둘 다 통과함):

```bash
set -a; . ./.env; set +a
.venv/bin/python -m tests.check_credentials
.venv/bin/python -m tests.test_offline          # 카드 렌더링까지 확인함
```

> 크로뮴이 `error while loading shared libraries` 로 죽으면 그때는 라이브러리가
> 모자란 것이라 관리자에게 `apt-get install` 을 요청해야 함.

## 3-A. systemd --user

유닛 파일에 `User=` 를 두지 않음 — 등록한 계정으로 실행됨.

```bash
mkdir -p ~/.config/systemd/user
cp deploy/weather-*.service deploy/weather-*.timer ~/.config/systemd/user/
systemctl --user daemon-reload

systemctl --user enable --now weather-mention.service   # 멘션 봇 (상시)
systemctl --user enable --now weather-cleanup.timer     # 정리 (매일 04:00)
systemctl --user enable --now weather-weekly.timer      # 주간 게시 (월 07:50)
systemctl --user enable --now weather-warning.timer     # 매일 특보 (화~금 08:00)
# Actions 에 크론을 넣어 그쪽에서 게시한다면 weather-weekly.timer 는 켜지 않음 (§4)

systemctl --user status weather-mention
systemctl --user list-timers 'weather-*'
journalctl --user -u weather-mention -f
```

**실패 알림.** 주간 게시·매일 특보 게시·정리가 실패하거나 멘션 봇이 10분에 5번 죽으면 `weather-alert@.service` 가
`.env` 의 `SLACK_ALERT_CHANNEL` 로 그 회차 로그를 보냄(위 `cp` 에 함께 들어감, enable 불필요).
봇이 그 채널에 있어야 함. 시험하면 알림 채널에 실제로 올라감:

```bash
systemctl --user start weather-alert@weather-weekly.service
journalctl --user -u weather-alert@weather-weekly -n 5   # «실패 알림 보냄» 이면 됨
```

### ⚠️ 로그아웃하면 꺼짐 — lingering

`systemd --user` 는 기본적으로 계정의 마지막 세션이 끝나면 함께 내려감.
**상시 실행인 멘션 봇에는 치명적임.** 관리자에게 한 번만 요청함:

```bash
sudo loginctl enable-linger <계정>
loginctl show-user <계정> -p Linger   # Linger=yes 여야 함
```

이게 켜지기 전까지는 SSH 를 끊으면 봇이 멈춤. 재부팅 후 자동 기동도 이 설정에 달려 있음.

명령은 전부 `systemctl --user`. `sudo systemctl` 로 쓰면 "유닛이 없다" 고 나옴.

## 3. systemd

```bash
sudo cp deploy/weather-*.service deploy/weather-*.timer /etc/systemd/system/
# 시스템 유닛의 %h 는 User= 와 무관하게 /root 로 풀림 — 경로를 /opt 로 바꾸고 실행 계정을 지정함
sudo sed -i -e 's#%h/workspace/weather_bot#/opt/weather_bot#g' \
            -e '/^\[Service\]/a User=weather' /etc/systemd/system/weather-*.service
sudo systemctl daemon-reload

sudo systemctl enable --now weather-mention.service   # 멘션 봇 (상시)
sudo systemctl enable --now weather-weekly.timer      # 주간 게시 (월 07:50) — Actions 로 게시하면 켜지 않음 (§4)
sudo systemctl enable --now weather-warning.timer     # 매일 특보 (화~금 08:00)
sudo systemctl enable --now weather-cleanup.timer     # 정리 (매일 04:00)

systemctl status weather-mention
systemctl list-timers 'weather-*'
journalctl -u weather-mention -f
```

정리 타이머는 꼭 켬 — 주간 게시·매일 특보·정리 같은 일회성 실행의 로그를 지우는 주체가 이 타이머뿐임.
loguru 의 회전(gz 압축 + 90일 폐기)은 자정을 넘겨 도는 멘션 봇에만 일어나고,
`weekly-weather.*` · `warning-daily.*` · `cleanup.*` 로그는 평범한 `.log` 로 남아 `bin/cleanup.py` 가
90일 뒤 지움. dry-run 산출물(`data/img/`)도 이 타이머가 치움. 디스크 캐시(`data/cache/` — 웨더아이
예상표 · 특보 발표기준 · 매일 특보의 기록)는 지우지 않음 — 파일마다 몇 KB 이고, 예상표·기준은 지우면 다음 실행이 다시 받음.
매일 특보의 기록(`warning-daily.json`)을 지우면 다음 회차가 지금 걸린 특보를 한 번 더 올림.

주간 게시를 수동으로 한 번 돌려보려면:

```bash
sudo systemctl start weather-weekly.service
sudo systemctl start weather-cleanup.service   # 정리도 같은 방식
sudo systemctl start weather-warning.service   # 매일 특보 — 새로 걸린 것이 있으면 실제로 올라감
```

## 4. 주간 게시는 한 곳에서만

주간 게시를 돌릴 수 있는 자리가 둘 — 서버의 타이머(`weather-weekly.timer`, 월 07:50 KST)와
GitHub Actions(`.github/workflows/weekly-weather.yml`).
**둘 다 살아 있으면 매주 두 번 올라감.** 하나를 반드시 끔.

저장소의 워크플로에는 `schedule:` 이 없음 — 기본은 **서버 타이머로 게시**하고, 워크플로는
손으로 한 번 돌리거나 dry-run 결과만 확인할 때(`workflow_dispatch`) 씀.

서버로 운영한다면(권장 — 멘션 봇이 어차피 여기 있고, 토큰이 한 곳에 모임) 워크플로에
`schedule:` 을 넣지 않음.

GitHub Actions 로 운영한다면 워크플로에 크론을 넣고, 서버 타이머를 먼저 끔:

```bash
systemctl --user disable --now weather-weekly.timer   # systemd --user
# root 가 있는 서버라면: sudo systemctl disable --now weather-weekly.timer
```

```yaml
on:
  schedule:
    - cron: "35 22 * * 0"     # 일 22:35 UTC = 월 07:35 KST. 크론은 늦게 뜰 수 있어 일찍 깨우고 POST_AT 까지 기다림
  workflow_dispatch:
```

멘션 봇은 상시 WebSocket 연결이라 Actions 로 옮길 수 없음. 서버에만 둠.

> **같은 슬랙 앱에 두 연결이 붙으면 한 멘션에 두 번 답함.** 개발 중 다른
> 자리에서 `src.mention` 을 띄워 뒀다면 서버로 옮긴 뒤 반드시 끔.

## 로그

`logs/{연}/{연.월}/{앱}.{날짜}.log`

```bash
cd ~/workspace/weather_bot                   # 저장소 위치
# 로그 파일명은 KST 기준 — UTC 서버에서 그냥 date 를 쓰면 09시 전엔 날짜가 어긋남
D=logs/$(TZ=Asia/Seoul date +%Y)/$(TZ=Asia/Seoul date +%Y.%m)
T=$(TZ=Asia/Seoul date +%F)
tail -50 "$D"/weather-mention.error.$T.log      # 오류만 — 여기부터 봄
tail -f  "$D"/weather-mention.$T.log            # 전체 흐름
```

멘션 봇 로그는 자정에 회전해 gz 로 압축되고 90일 뒤 지워짐(loguru). 주간 게시·매일 특보·정리 로그는
회전 없이 `.log` 로 남고, 정리 타이머(`bin/cleanup.py`)가 90일 뒤 지움.

**파이썬이 뜨기도 전에 죽은 경우**(venv 경로, `.env` 누락, 권한)는 앱 로거가
잡지 못하므로 journald 를 봄.

```bash
journalctl --user -u weather-mention -n 50            # systemd --user (root 서버는 --user 없이)
journalctl --user -u weather-weekly --since "1 week ago"
journalctl --user -u weather-warning --since today
```

읽는 법은 [`docs/logging.md`](../docs/logging.md).

## 운영

### 켜고 끄기

```bash
bin/start.sh             # 멘션 봇 + 타이머 (disable 해 둔 타이머는 건너뜀)
bin/start.sh -r          # 코드를 갱신한 뒤 — 떠 있는 멘션 봇을 다시 띄움
bin/start.sh mention     # 멘션 봇만 (timers 도 됨)
bin/stop.sh              # 전부 끔. disable 은 하지 않아 재부팅하면 다시 켜짐
bin/stop.sh timers       # 이번 주 게시를 건너뛸 때 — 매일 특보·정리도 멈춤
```

systemd 유닛이 등록돼 있으면(§3 · §3-A) 그 유닛을 켜고 끔. **유닛이 없으면 멘션 봇을
백그라운드 프로세스로 직접 띄움** — 이때는 죽어도 되살아나지 않고, 재부팅하면 꺼지며,
주간 게시·매일 특보·정리 예약도 없음. 콘솔 출력은 `logs/weather-mention.console.log`, PID 는
`data/mention.pid`. 스크립트 밖에서 띄운 멘션 봇이 있으면 경고함(한 멘션에 두 번 답함).

### 코드 갱신

```bash
cd ~/workspace/weather_bot
git switch main                               # 되돌리기로 태그·커밋에 가 있었다면 main 으로 (이미 main 이면 그대로)
grep ^version pyproject.toml                  # 올리기 전 버전 — 아래 «올릴 때» 를 이 다음 버전부터 봄
git pull
```

**버전마다 따로 할 일**(`.env` 키 이름 · 의존성 · 유닛 파일) — 방금 받은 [`CHANGELOG.md`](../CHANGELOG.md) 에서
위 버전 다음부터 지금 버전까지의 «올릴 때» 를 모두 함. 재가동보다 먼저.

```bash
uv sync --frozen                              # uv.lock 이 바뀌었을 때만 실제로 설치함. 모델 extra 를 쓰면 --extra 도 매번 (§2)
# deploy/*.service · *.timer 가 바뀌었을 때만 — 복사본을 systemd 가 읽음. 재가동보다 먼저
cp deploy/weather-*.service deploy/weather-*.timer ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user restart weather-warning.timer  # *.timer 가 바뀌었을 때만 — 다음 시각을 새로 잡음
bin/start.sh -r mention                       # 멘션 봇은 상시라 다시 띄워야 반영됨
```

> root 가 있는 서버라면 git 은 `sudo -u weather git …`, systemctl 은 `sudo systemctl …` 로 읽음.
> 유닛 파일은 §3 처럼 `sed` 까지 해서 복사함.

주간 게시·매일 특보·정리는 타이머가 매번 새로 실행하므로 재시작할 것이 없음(유닛 파일이 바뀌었으면 위 복사·restart 만).

### 되돌리기

먼저 [`CHANGELOG.md`](../CHANGELOG.md) 에서 되돌릴 버전보다 새 버전들(지금 버전까지)의 «되돌릴 때» 를 봄 —
옛 버전으로 checkout 하면 이 파일이 없거나 새 항목이 없으므로 그 전에 읽음(`git show main:CHANGELOG.md`).

```bash
git log --oneline -5                             # 방금 pull 만 되돌리려면 그 앞 커밋 (pull 직후라면 ORIG_HEAD)
git tag                                          # 버전 태그(v0.6.0 부터)
git checkout <vX.Y.Z 또는 커밋>
uv sync --frozen                                 # 모델 extra 를 쓰면 --extra 도 함께 (§2)
# «되돌릴 때» 의 .env 일은 여기서. 유닛은 되돌린 버전 것을 복사하고 reload
cp deploy/weather-*.service deploy/weather-*.timer ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user restart weather-warning.timer     # *.timer 가 바뀌었을 때만
bin/start.sh -r mention                          # 재시작 한도(10분에 5번)에 걸려 있어도 다시 띄움
```

다시 올릴 때는 «코드 갱신» 그대로 — 그 안의 `git switch main` 이 태그·커밋에서 빠져나옴.

### 상태 확인

```bash
systemctl --user status weather-mention          # 상시 봇이 살아 있나
systemctl --user list-timers 'weather-*'         # 다음 실행 시각
systemctl --user start weather-weekly.service    # 게시를 지금 한 번 (월요일이 아니면 아래 경고)

# 주 중간에 «다음 주» 결과만 미리 보기 (슬랙 전송 없음)
./deploy/run-weekly.sh --dry-run --week-offset 1 --no-wait
# 매일 특보 — 지금 올릴 글만 (전송·기록 없음)
./deploy/run-warning.sh --dry-run
```

> 주 중간에 `weather-weekly.service` 를 그냥 돌리면 지난 요일을 비운 채 **실제로 게시됨**(빈 날 3일 이하).
> 4일 이상 비면(대개 금요일 이후) «기온을 얻지 못해» 로 게시를 건너뜀 — 지난 날짜에는 예보가 없기
> 때문이며 고장이 아님. 결과만 보려면 위 `--dry-run --week-offset 1` 을 씀.

### 게시가 안 나갔을 때

실패 알림(`SLACK_ALERT_CHANNEL`)이 왔다면 거기 오류 줄과 볼 명령이 있음. 로그 읽는 법은 [`docs/logging.md`](../docs/logging.md).

1. `journalctl --user -u weather-weekly --since "1 week ago"` — 유닛이 뜨긴 했나
2. 떴는데 실패했다면 `logs/.../weekly-weather.error.*.log` 에 이유가 있음
3. `봇이 채널에 없습니다` → 해당 채널에서 `/invite @날씨 알리미`
4. `환경변수 SLACK_WEATHER_CHANNEL 가 필요합니다` → `.env` 키 이름([`CHANGELOG.md`](../CHANGELOG.md) 0.8.5 «올릴 때»)
5. `기온을 얻지 못해` → 기상청 페이지 구조가 바뀌었을 수 있음.
   `LOG_LEVEL=DEBUG` 로 한 번 돌려 응답 크기를 봄(정상은 수십 KB)

매일 특보가 안 올라왔다면 먼저 `journalctl --user -u weather-warning --since today` 와 `logs/.../warning-daily.*.log`.
`특보의 종류·수준·시도가 앞서 올린 것과 같아 게시하지 않습니다` 는 정상 — 바뀐 것이 없거나(같은 시도 안의 시군·예비특보
때만 바뀐 것 포함) 월요일 주간 게시가 이미 실었음. 나머지 줄은 [`docs/logging.md`](../docs/logging.md) «매일 특보».

## 참고

- `.env` 는 `KEY=값` 한 줄씩, 따옴표·변수 확장 없이 둠 — systemd(`EnvironmentFile`)와
  `deploy/_env.sh` 가 함께 읽는데 따옴표 처리가 서로 다름(_env.sh 는 따옴표를 값에 남김).
- 멘션 봇은 광역 예보를 1시간 캐시함. 기상청은 하루 네 번만 갱신하므로
  멘션마다 긁을 이유가 없고, 남의 서버에 대한 예의이기도 함. 시도·동 동네예보는 멘션마다 받음.
