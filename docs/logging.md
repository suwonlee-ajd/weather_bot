# 로그와 디버깅

## 어디를 보나

연·월 폴더 아래 앱 이름과 날짜로 쌓임. 서버를 옮겨 다녀도
찾는 자리가 같음.

```
logs/2026/2026.09/weather-mention.2026-09-12.log         ← INFO 이상 전부
logs/2026/2026.09/weather-mention.error.2026-09-12.log   ← WARNING 이상만
logs/2026/2026.09/weekly-weather.2026-09-12.log          ← 월요일 정기 게시
logs/2026/2026.09/warning-daily.2026-09-12.log           ← 매일 특보 (평일 08:00·12:00, 월 12:00)
logs/2026/2026.09/cleanup.2026-09-12.log                 ← 매일 04:00 정리
logs/2026/2026.09/weather-alert.2026-09-12.log           ← 실패 알림을 보낸 기록
     └연┘ └─연.월─┘ └────앱 이름────┘ └──날짜──┘
```

| 파일 | 내용 |
|---|---|
| `*.error.{날짜}.log` | **WARNING 이상만.** 오류를 찾을 때 여기부터 봄 |
| `*.{날짜}.log` | INFO 이상 전부. 오류 앞뒤 맥락이 필요할 때 |
| `*.{날짜}.log.gz` | 멘션 봇의 지난 날짜 파일. 자정 회전 때 압축됨 — `zcat`·`zgrep` 으로 봄 |
| `logs/weather-mention.console.log` | 유닛 없이 `bin/start.sh` 로 띄운 멘션 봇의 콘솔. 파이썬이 **뜨기 전에** 죽은 경우(venv 경로, `.env` 누락)를 봄. 띄울 때마다 비움 |
| journal | systemd 로 돌면 콘솔 출력이 여기로 감. `journalctl --user -u weather-mention -n 50` (root 서버는 `sudo journalctl -u weather-mention -n 50`). 주간 게시·매일 특보·정리는 `-u weather-weekly` · `-u weather-warning` · `-u weather-cleanup`, 실패 알림은 `-u 'weather-alert@*'` |

```bash
D=logs/$(date +%Y)/$(date +%Y.%m)
tail -50 "$D"/weather-mention.error.$(date +%F).log
```

날짜를 연·월로 갈라 두는 이유는 한 디렉토리에 파일이 무한정 쌓이면 목록
조회부터 느려지기 때문.

**회전·보관** — 자정을 넘겨 떠 있는 멘션 봇만 loguru 가 회전시킴. 그때 지난
파일을 `gz` 로 압축하고 90일 지난 것을 지움. 한 번 돌고 끝나는 주간 게시·매일 특보·정리
(`weekly-weather.*`·`warning-daily.*`·`cleanup.*`·`weather-alert.*`)는 회전이 일어나지 않아 `.log` 그대로 남고, 90일 뒤
`bin/cleanup.py`(매일 04:00 `weather-cleanup.timer`)가 지움 —
loguru 는 회전할 때만 압축·삭제하고, 프로세스가 끝날 때는 하지 않기 때문.
위치는 `LOG_DIR` 환경변수로 옮길 수 있음. `logs/` 는 `.gitignore` 에 있음.

## 오류가 났을 때

systemd 로 돌면 실패는 알림 채널(`SLACK_ALERT_CHANNEL`)로 먼저 옴 — 그 회차의 오류 줄과 볼 명령(`journalctl …`)이
들어 있음. 알림이 안 왔는데 이상하면 `weather-alert.*` 로그와 `journalctl --user -u 'weather-alert@*'` 를 봄.

```bash
D=logs/$(date +%Y)/$(date +%Y.%m)
tail -50 "$D"/weather-mention.error.$(date +%F).log   # 최근 오류
zcat -f "$D"/*.error.*.log* | grep -c ERROR             # 이번 달 빈도 (압축된 파일 포함, 합계)
```

멘션 봇의 실패는 **질문 원문이 같은 줄에 남음.** 그대로 재현하면 됨. 멘션 처리 줄은
`weather-mention` 로거로 찍힘.

```
2026-09-12 10:15:02 ERROR   weather-mention:_answer_slowly:137 - 응답 생성 실패 user=U0B2… ch=C0BD… ts=1788.001 query='<@U1> 역삼동 날씨'
Traceback (most recent call last):
  ...
```

```bash
.venv/bin/python -c "from src.mention.answer import answer; print(answer('역삼동 날씨').text)"
```

`answer()` 가 멘션의 진입점임. `build_reply()` 는 첫눈·단풍·꽃 갈래를 건너뛰어 그쪽 질문은
재현되지 않음.

## 로그 읽는 법 — 자주 나오는 것들

### `요청 실패 url=… status=500`
기상청 쪽 장애. 코드 문제가 아님. 월요일 게시 기준으로 통보문이 월~목, 중기예보가 금~ 을 덮음.

- 중기예보만 죽으면 금~일이 비어도(3일) 게시는 계속됨.
- **통보문이 죽으면 월~목 4일이 비어 게시를 포기함.** 이때 뒤이어
  `7일 중 4일의 기온을 얻지 못해… 기상청 페이지 구조가 바뀌었을 수 있습니다` 가 찍히지만
  파서 문제가 아님. 그보다 앞서 찍힌 `수집 실패 — fetch_notice …` 줄로 가려냄.

### `요청 실패` 없이 값만 비었을 때
상태 200 인데 결과가 없으면 **페이지 구조가 바뀐 것**임. 응답 본문이 비정상적으로
작은지 봄(정상은 통보문 80KB·중기예보 페이지 90KB 안팎 — 중기예보 숫자는 격자 조각이라 한 조각 1~10KB). 크기를 찍는
`요청 성공 url=… status=200 82755B` 는 DEBUG 줄이라 기본(INFO) 로그에는 없음 —
로그 수준을 낮춰 다시 돌림:

```bash
LOG_LEVEL=DEBUG .venv/bin/python -m src.query 부산
```

조회 CLI 는 결과를 stdout 으로 내므로 `LOG_LEVEL` 을 주지 않으면 WARNING 만 남김. 로그는 콘솔(stderr)과
`logs/…/query.{날짜}.log` 에 남음.

### `7일 중 N일의 기온을 얻지 못해…`
뒤에 붙는 문장으로 갈림.

- `지난 날짜라 예보가 없습니다 — 주 중간 실행이면 정상입니다` → **정상.**
  기상청은 지난 날짜를 예보하지 않음. 월요일 정기 게시에서는 나오지 않음.
- `기상청 페이지 구조가 바뀌었을 수 있습니다` → 미래 날짜가 비어 있다는 뜻.
  그보다 앞서 `수집 실패 — fetch_…` 줄이 있으면 기상청 장애, 없으면 **진짜 이상** —
  파서를 봐야 함.

### `중기예보 격자를 읽지 못했습니다 — 모양이 바뀌었을 수 있음 (…)`
중기예보 격자(`src/kma/grid.py`)의 모양이 예상과 다름. 금~일만 비고 통보문 구간은 그대로 나감.
괄호 안이 원인:

- `허용하지 않는 압축 방식 '…'` · `허용하지 않는 자료형 '…'` → 기상청이 저장 방식을 바꿈. 바이트만 내놓는 방식이면
  `grid.ALLOWED_CODECS` 에 더함 — `pickle` 처럼 객체를 되살리는 방식은 더하지 않음(코드 실행 위험).
- `KeyError: '…/.zarray'` → 변수 이름이 바뀜. `.zmetadata` 를 받아 이름을 봄.
- `이 조각 모양은 읽지 않음` → 조각 나누기가 바뀜.

`중기예보 격자를 찾지 못했습니다 (…UTC)` 는 사흘치 발표분이 모두 없다는 뜻 — 경로(`mid_term.GRID_DIR`)가 바뀌었는지 봄.

### `점검 실패 — …` (주간 게시)
게시 맨 앞의 헬스체크. 무엇이 실패했느냐로 갈림.

- `슬랙 인증 실패` · `슬랙 접속 실패` → 게시하지 않고 끝남(`슬랙 점검에 실패해 게시하지 않습니다`).
  `python -m tests.check_credentials` 로 토큰을 봄
- `기상청 접속 실패` → 기록만. 날씨 영역도 실패하면 뒤이어 `지어낸 날씨를 올리지 않기 위해 게시를 건너뜁니다`
- `Chromium 실행 실패` → 기록만. 카드·지도 없이 글과 일기도만 올라감

### `X 영역 실패 — 이 영역은 빠짐 (N초)`
카드·일기도·특보·벚꽃·장마·폭염·태풍·단풍·눈 중 하나가 실패해 그 영역만 뺀 것. 같은 줄의 traceback 이 원인 —
대개 `요청 실패 …`(자료원 장애)라 코드 문제가 아님. 걸린 시간이 20초 안팎이면 자료원 시간 초과.
`X 영역이 300초 안에 끝나지 않아` 는 영역 전체 한도(`SECTIONS_TIMEOUT_SEC`)를 넘긴 것.
영역마다 `X 영역 완료` · `해당 없음`(철이지만 실을 것이 없음)도 INFO 로 남음.

### `X 영역 — 날씨가 없어 건너뜀`
1번 날씨가 실패해, 그 예보를 쓰는 카드·장마·폭염·태풍·첫눈이 만들지 않고 빠진 것(INFO, traceback 없음).
원인은 앞의 날씨 오류와 `지어낸 날씨를 올리지 않기 위해 게시를 건너뜁니다` 에 한 번만 있음 — 이 줄은 무시해도 됨.

`그림을 그리지 못해 빼고 게시합니다 — X 지도` 는 영역은 살고 그림만 빠진 것(글·출처는 실림). 대개 Chromium 문제.

### `기상청 태풍정보 — 진행 중 N개 …`
태풍 목록을 읽은 결과(INFO) — 예보관 서술에 «태풍» 이 있는 주에만 받음(그 밖의 주는 이 줄 없이
`태풍 영역 해당 없음`). 0개면 뒤이어 `태풍 영역 해당 없음` — 진행 중인 태풍이 없다는 뜻이라 정상.

- `기상청 태풍정보를 받지 못해 예보관 서술만 싣습니다 — …` (WARNING) → 태풍정보는 실패했지만 서술에 태풍 줄이
  있어 그 줄만 실은 것. 서술에도 없으면 `태풍 영역 실패`
- 원인에 `HTML 이 왔습니다 (경로 변경 의심)` · `형식 변경 의심` 이 있으면 날씨누리 태풍 지도가 읽는 파일의 자리나
  모양이 바뀐 것 — [`forecast-format.md`](forecast-format.md) «태풍» 을 보고 지도 스크립트와 견줌

### 매일 특보 (`warning-daily`)
회차마다 한 줄로 끝남.

- `특보의 종류·수준·시도가 앞서 올린 것과 같아 게시하지 않습니다` → **정상.** 같은 시도 안의 시군이나 예비특보 때만
  바뀌어도 이 줄. 앞서 올린 것은 `data/cache/warning-daily.json`
- `특보 게시 — 대설 경보 강원도, …` → 올림(지금 걸린 것 모두)
- `특보가 풀리기만 해 게시하지 않고 기록만 맞춥니다 — 남은 것: …` → **정상.** 새로 걸린 것 없이 풀리기만 함.
  해제 알림은 올리지 않음(`없음` 이면 모두 풀림)
- `특보를 받지 못해 게시하지 않습니다 — …` → 기상청 장애(실패 알림이 감). 다음 회차가 다시 봄
- `기록을 남기지 못했습니다 — …` → `data/cache/` 쓰기 권한·디스크를 봄. 고치기 전까지 회차마다 같은 글이 다시 올라가거나
  (올린 뒤) 실패 알림이 감(풀리기만 했을 때)
- `특보 조언 표에 없는 종류·수준 — …` (WARNING) → 기상청이 특보 종류·수준을 바꾼 것. 글은 그 말만 빼고 나감 —
  `src/advice/phrases.py` 의 `WARNING_TIPS` 를 발표기준([`forecast-format.md`](forecast-format.md) «특보»)에 맞춤

### `슬랙 전송 실패 … error=not_in_channel`
코드가 아니라 슬랙 설정. 해당 채널에서 봇을 초대함.
`missing_scope` 면 토큰 스코프(`chat:write`, `files:write`)를 확인함.
이 꼴은 멘션 봇의 줄임. 주간 게시는 같은 원인을 `봇이 채널(C…)에 없습니다…` /
`토큰 스코프를 확인하세요…` 로 남김.

## 남기지 않는 것

- 슬랙 토큰·`.env` 값 — 어떤 수준에서도 로그에 넣지 않음.
- 사용자 발화는 질문 원문 200자까지만. 재현에 필요한 최소량.
- `slack_bolt`·`slack_sdk`·`urllib3`·`requests` 의 잡담은 WARNING 으로 눌러 뒀음. 예외는 세션 수립 한 줄
  (`A new session has been established`) — 첫 연결과 재연결 성공(대략 5시간마다)을 확인하려고 남김. Bolt 는 앱을
  만들 때 자기 로거를 루트 수준으로 되돌리므로 `src/mention/bot.py` 가 앱을 만든 뒤 필터(`session_only`)로 거름.

## 산출물 보존 — `data/`

로그 바깥에도 쌓이는 것이 있음. dry-run 을 돌릴 때마다 PNG 가 1MB 가까이
남음. 여기는 loguru 가 관여하지 않으므로 `src/common/retention.py` 가 맡음.

```
data/img/weekly-weather-20260914.png   ← 우리가 만든 주간 카드
data/img/foliage-20260914.png          ← 우리가 만든 단풍 지도 (단풍 소식이 있을 때만)
data/img/snow-20261102.png             ← 우리가 만든 눈 현황 지도 (눈 예보가 있을 때만)
data/img/blossom-20260330.png          ← 우리가 만든 벚꽃 지도 (벚꽃 소식이 있을 때만)
data/img/typhoon-20260831.png          ← 우리가 만든 태풍 예상 경로 지도 (태풍 문단이 실릴 때만)
data/img/heat-20270719.png             ← 우리가 만든 더위 지도 (더위 소식이 있고 중기예보 도시별 값이 있을 때만)
data/img/surf_2026091200.png           ← 기상청에서 받아 온 지상일기도
data/cache/weatheri-foliage-2026.json  ← 웨더아이 단풍 예상표를 읽은 결과 (정리하지 않음 — 아래)
data/cache/weatheri-blossom-2026.json  ← 웨더아이 벚꽃 예상표를 읽은 결과 (정리하지 않음 — 아래)
data/cache/warning-criteria.json      ← 기상청 특보 발표기준 (주간 게시마다 다시 받아 견주고, 바뀌면 덮어씀)
data/cache/warning-daily.json         ← 매일 특보가 마지막으로 올린 종류·수준·시도 (주간 게시도 실은 특보를 여기 남김)
```

**`data/cache/` 는 정리하지 않음.** 웨더아이 예상표(PDF)는 해마다 한 번 나오고 바뀌지 않으므로, 한 번
읽은 해의 표를 JSON 으로 남겨(`src/common/store.py`) 다음 실행부터는 웨더아이 목록·게시물·PDF 를 받지 않음 —
주간 게시는 철 밖에도 매주 돌기 때문. 아직 안 올라왔거나 읽다 실패한 해는 남기지 않아 다음 실행이 다시 받음.
주제·해마다 1KB 남짓이라 쌓여도 문제가 없고, 지우면 다음 실행이 다시 받을 뿐임. 웨더아이가 표를 고쳐
올렸으면 그해 파일을 지움. 로그의 `디스크 캐시 사용 — …` · `디스크 캐시 저장 — …` 이 읽고 남긴 자리.
특보 발표기준은 드물게 바뀌므로 주간 게시마다 다시 받아 남긴 것과 견줌 — 바뀌면 덮어쓰고 `warning-criteria 가 바뀌어 새로 남깁니다 — 대설, …` 경고를 남김. 못 받은 주는 그대로 둠.
매일 특보의 기록(`warning-daily.json`)은 다시 받을 수 있는 자료가 아니라 «어디까지 올렸나» 임 — 지우면 다음 회차가
지금 걸린 특보를 다시 올림(같은 특보가 한 번 더 올라갈 뿐 그 뒤는 평소대로).
위치는 `DATA_DIR` 을 따름(상대 경로면 저장소 기준) — dry-run 의 `--data-dir` 은 산출물 PNG 만 옮김.

**한 자리에 모으고 보존 기간만 파일명으로 가름.** 디렉터리를 나눠 봐야
파일명이 이미 `weekly-weather-*` · `foliage-*` · `snow-*` · `blossom-*` · `typhoon-*` · `heat-*` · `surf_*` 로 갈리므로 얻는 것이 없음.
같은 디렉터리를 패턴만 달리해 여러 번 훑음.

| 상수 | 값 | 대상 |
|---|---|---|
| `retention.CARD_KEEP_DAYS` | `14` | `weekly-weather-*.png` 주간 카드, `foliage-*.png` 단풍 지도, `snow-*.png` 눈 현황 지도, `blossom-*.png` 벚꽃 지도, `typhoon-*.png` 태풍 예상 경로 지도, `heat-*.png` 더위 지도 |
| `retention.CHART_KEEP_DAYS` | `30` | `surf_*.png` 일기도 |
| `logsetup.RETENTION_DAYS` | `90` | `logs/` — 주간 게시·정리 로그는 이것만 지움(멘션 봇 로그는 loguru 도 지움) |

일기도가 카드보다 긴 이유는 **다시 받을 수 없기 때문.** 카드는 코드가
언제든 다시 만들지만, 기상청은 일기도를 2일치만 보관함.

셋 다 **`0` 이면 지우지 않음.** «0 = 전부 삭제» 로 읽히면 사고가 나기 때문.

기준은 파일명의 날짜가 아니라 **수정 시각**임. 같은 날짜로 여러 번
덮어써도 마지막 실행 시점이 기준이 되어 «최근에 본 것» 이 살아남음.

정기 게시가 dry-run 으로 돌 때 **이번 산출물을 쓰기 직전에** 지난 것을
치움 — 방금 쓴 파일이 정리 대상에 걸리지 않는 순서.

## 손으로 정리하기 — `bin/cleanup.py`

평소에는 정리 타이머(`weather-cleanup.timer`, 매일 04:00)가 부르므로 손으로 부를 일이 없음.
필요한 때는 봇을 한참 안 돌려 정리가 밀렸을 때, 보존 기간을 줄인 직후 바로 반영하고 싶을 때,
systemd 가 없는 서버에서 cron 으로 정리만 따로 돌릴 때.

```bash
bin/cleanup.py --dry-run                  # 무엇이 지워지는지 먼저 봄
bin/cleanup.py                            # 실제로 지움
bin/cleanup.py --days 30                  # data/ 만 덮어씀
bin/cleanup.py --days 30 --include-logs   # 로그까지 함께
```

어디서 불러도 프로젝트 `.venv` 의 파이썬으로 다시 실행됨(loguru 가 거기에만 있음).

`--days` 는 **로그에 적용되지 않음.** 디스크를 비우려고 `--days 1` 을 쳤다가
90일치 디버깅 기록을 잃는 일이 없도록, 로그는 `--include-logs` 를 명시해야
포함됨.

```
  data/img/weekly-weather-*.png (14일) — 지울 것 1개 145KB
      weekly-weather-20260914.png
  data/img/surf_*.png (30일) — 지울 것 0개 0B
  data/img/foliage-*.png (14일) — 지울 것 0개 0B
  data/img/snow-*.png (14일) — 지울 것 0개 0B
  data/img/blossom-*.png (14일) — 지울 것 0개 0B
  data/img/typhoon-*.png (14일) — 지울 것 0개 0B
  data/img/heat-*.png (14일) — 지울 것 0개 0B
  logs/*.log* (90일) — 지울 것 1개 2KB
      2026/2026.06/weekly-weather.2026-06-01.log

지울 수 있음: 2개 147KB
```

(실제 출력의 경로는 절대 경로로 찍힘.)

파일을 다 지우고 남은 `logs/2026/2026.06/` 같은 빈 껍데기도 함께 치움.
슬랙 토큰 없이 돌아가므로 정리만 하는 자리에서도 쓸 수 있음.

**우리가 만든 파일만 지움.** `data/` 는 사용자도 열어 보는 자리라서
`weekly-weather-*.png` · `foliage-*.png` · `snow-*.png` · `blossom-*.png` · `typhoon-*.png` · `heat-*.png` · `surf_*.png` 처럼 패턴으로 좁혀 둠
(`logs/` 는 `*.log*`). 거기 따로 저장해 둔 파일은 아무리 오래돼도 건드리지 않음.

> `data/` 는 **산출물** 자리. 행정동 목록처럼 계속 변하는 참조 자료의
> 스냅샷은 여기 두지 않음 — 그건 매번 기상청에서 받아 옴(`src/kma/dong_zone.py`).
> 예외는 한 번 나오면 바뀌지 않는 웨더아이 예상표와, 바뀌었는지 견줄 특보 발표기준, 매일 특보가 어디까지 올렸는지의
> 기록뿐(`data/cache/`).

## 시간대

로그 파일명과 자정 회전은 **프로세스의 시간대**를 따름. 서버가 UTC 면
KST 새벽 0~9시 로그가 전날 파일에 들어가고, 회전도 KST 09시에 일어남 —
근무 시간 한가운데서 파일이 갈림.

그래서 실행하는 모든 자리에 `TZ=Asia/Seoul` 을 박아 둠.

| 자리 | 어디에 |
|---|---|
| systemd | `Environment=TZ=Asia/Seoul` |
| GitHub Actions | 워크플로 최상단 `env:` |
| 로컬·수동 실행 | `.env` 의 `TZ` |

systemd 도 셸을 거치지 않아 로그인 셸의 `TZ` 를 물려받지 않음.
유닛 파일의 `Environment=` 에 직접 넣어야 함.
