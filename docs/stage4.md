# 4단계 SQLite 습관 기록과 ntfy 알림

## 실행 모드

프로젝트 루트에서 기존 `.venv`를 사용합니다.

| 명령 | 동작 |
| --- | --- |
| `.venv/bin/python main.py --stage4-demo` | 임시 DB에 합성 습관 3건을 저장하고 통계와 Dry Run 전송 결과를 JSON으로 출력합니다. 실행이 끝나면 임시 DB가 정리됩니다. |
| `.venv/bin/python main.py --web` | 카메라 없이 상태, SQLite 기록·통계와 알림 API를 엽니다. |
| `.venv/bin/python main.py --monitor` | 습관 감지 화면, SQLite 기록·통계와 알림 API를 엽니다. 화면에서 **카메라 시작**을 눌러야 장치를 엽니다. |
| `.venv/bin/python main.py --init-db` | DB를 초기화하거나 이전 스키마를 마이그레이션합니다. |
| `.venv/bin/python main.py --habit-test` | 메모리에서 세션을 집계하는 기존 3단계 테스트를 실행합니다. |
| `.venv/bin/python main.py --camera-test` | 관절 추적과 신뢰도만 보여 주는 기존 카메라 테스트를 실행합니다. |

`--web`과 `--monitor`는 `127.0.0.1:5000`에서 실행합니다. VS Code Remote SSH에서 포트 **5000**을 전달한 뒤
`http://127.0.0.1:5000/`에 접속합니다. 서버는 한 번에 하나를 실행합니다. `--monitor`에서는 **카메라 중지**로 장치를 닫고 터미널에서 `Ctrl+C`로 서버를 종료합니다.
설정을 바꾸려면 `config/default.toml`을 `config/local.toml`로 복사하고 `--config config/local.toml`을 붙여 실행합니다.
데모는 임시 DB와 Dry Run을 사용하며 운영용 DB 경로, ntfy 설정과 카메라 수명주기에 영향을 주지 않습니다.

## 저장과 복구

DB 기본 경로는 `data/habits.sqlite3`입니다. `--web`, `--monitor`, `--init-db`가 기존 스키마를 자동 확인합니다.
첫 실행에서 트랜잭션 하나로 기존 행의 정수 ID, 행동 분류, 시각, 지속 시간과 반복 수를 보존합니다.
이전 ID에서 `legacy-<id>` 이벤트 ID를 만들고, 좌우 정보가 없던 행은 `unknown`, 감지 확정 시각과 점수는 `null`로 둡니다.
이전 `hand_to_face`는 역사 기록으로 유지합니다. 시각은 UTC로 정규화하며, 기존에 시간대가 생략된 ISO 시각은 이전 스키마 규약에 따라 UTC로 해석합니다.
해석할 수 없는 시각이나 미지원 스키마가 발견되면 마이그레이션을 롤백합니다.

| 테이블 | 주요 필드와 용도 |
| --- | --- |
| `habit_events` | 고유 `event_id`, 행동과 좌우, 시작·감지 확정·종료·마지막 관측 시각, 관측 지속 시간, 다리의 반복 진동 수, 점수와 점수 유형, 상태와 종료 이유 |
| `notifications` | 자동 경고의 고유 이벤트 키, 테스트 알림 종류, 모드, 전송 상태, 시도 횟수, 실패 이유, 생성·갱신·재시도 시각 |
| `alert_settings` | API로 저장한 전체·행동별 경고 정책, 임계값, 쿨다운 |

새 이벤트를 감지 확정 시 저장하고, 살아 있는 동안 마지막 관측 기준 약 1초마다 체크포인트를 남깁니다.
경고 조건을 충족하면 동일 트랜잭션에서 경고도 등록합니다. 종료 시 같은 이벤트 행의 마지막 관측 시각, 누적 지속 시간과 상태를 갱신합니다.
짧은 가림 뒤에는 3단계 이벤트 ID를 유지하며 미관측 시간을 누적하지 않습니다. 비정상 종료로 이어진 `active` 행은 다음 실행에서
마지막 DB 체크포인트를 종료 시각으로 삼아 `unobservable`로 기록합니다. 마지막 체크포인트 이후에만 관측한 구간은 복구 결과에 포함되지 않습니다.
**세션 통계 초기화**는 화면의 세션 집계만 지우며 이미 기록된 행이나 진행 중인 이벤트의 고유 ID에 영향을 주지 않습니다.
이벤트 최초 감지와 종료 사이에 입 주변 행동이 더 구체적으로 분류되면 이전 얼굴 만지기 행은 `reclassified`로 보존하고 조회·집계에서 제외합니다.

조회에 시작 시각, 행동·시각, 알림 시각 인덱스를 활용합니다. SQLite 연결은 작업 단위로 열고 닫으며, 쓰기 요청은 트랜잭션과 SQL 파라미터 바인딩을 사용합니다.
동일 DB를 동시에 여는 4단계 서버는 파일 잠금으로 조정합니다.

## 통계 계산

저장과 조회 경계에는 UTC를 사용합니다. 사용자 통계는 **Asia/Seoul** 자정부터 다음 자정 직전까지이며, 이벤트는 한국 시간의 **시작 날짜와 시작 시간대**에 귀속합니다.
자정을 넘긴 행동의 관측 지속 시간은 시작일에 전부 포함합니다. 진행 중 이벤트에는 저장된 체크포인트까지의 지속 시간을 사용하고, 종료하면 같은 행을 갱신하므로 한 번만 집계합니다.
오늘과 어제, 최근 7일·30일 또는 지정 기간의 건수, 날짜별·시간대별·행동별 집계, 합계·평균·최장 지속 시간, 좌우 다리 비교와 가장 자주 발생한 행동을 제공합니다.
자료가 없는 날짜와 시간대에는 0을 반환합니다. 어제 0건일 때는 증감 건수를 제공하고 증감률을 `null`로 둡니다.

## 경고와 중복 방지

| 정책 | 초기값 |
| --- | --- |
| 다리 떨기 | 관측 5초 |
| 손톱 물어뜯기 의심 행동 | 관측 2초 |
| 얼굴 만지기 | 관측 3초 |
| 동일 습관 쿨다운 | 30초. 다리의 좌우는 같은 습관으로 봅니다. |

확정 상태에서 새로 유효 관측을 하며 기준 시간을 충족할 때만 경고를 등록합니다. 같은 이벤트에는 DB의 고유 키로 경고를 하나만 연결합니다.
쿨다운 중 기준에 도달한 이벤트는 `suppressed`로 기록하며, 해당 연속 이벤트는 나중에 다시 보내지 않습니다.
전체 또는 행동별 정책을 끄면 아직 대기 중인 해당 경고가 취소됩니다. 입 주변 행동 재분류 시에도 해당 얼굴 만지기의 대기 알림을 취소합니다. 이미 전송된 경고는 이력에 남습니다.

별도 작업이 알림을 `sending`으로 기록하고 HTTPS 요청을 보냅니다. 연결 전 실패와 짧은 대기를 요구하는 HTTP 429만 최대 3회 시도합니다.
송신 후 응답이 끊기거나 성공 여부가 모호한 응답을 받으면 `uncertain`으로 기록합니다. 재실행 시 기존 `sending`은 `uncertain`, `pending`은 `cancelled`로 복구합니다.
`sent`는 ntfy의 HTTP 접수를 뜻합니다. 스마트폰 수신 여부는 ntfy 앱에서 확인합니다. Dry Run은 `mocked`, 명확한 거부는 `failed`로 기록하며 상세 이유는 API로 조회합니다.

## ntfy 설정과 스마트폰 구독

6단계의 초기 설정은 `mode = "ntfy"`, `ntfy_server = "https://ntfy.sh"`, `ntfy_topic = "habisense"`입니다. 모의 전송을 사용하려면 `config/local.toml`의 `[notifications]`에서 `mode = "dry_run"`을 지정합니다.
접근 권한이 제어된 비공개 토픽을 권장합니다. 공개 토픽에는 민감한 내용을 넣지 마세요. 전송에는 토픽, 알림 제목과 간단한 행동 메시지만 사용합니다.
[ntfy 게시 및 인증 문서](https://docs.ntfy.sh/publish/)

같은 Pi 터미널에서 토픽과 토큰을 입력한 뒤 서버를 실행합니다. `read -rs`는 입력을 화면에 표시하지 않습니다. 토큰을 사용하지 않는 환경은 토큰 입력을 비워 둘 수 있습니다.

```bash
read -rs -p 'ntfy 토픽 입력 > ' HABISENSE_NTFY_TOPIC
printf '\n'
read -rs -p 'ntfy 토큰 입력 > ' HABISENSE_NTFY_TOKEN
printf '\n'
export HABISENSE_NTFY_TOPIC HABISENSE_NTFY_TOKEN
.venv/bin/python main.py --web --config config/local.toml
```

`ntfy_server`에는 토픽을 제외한 HTTPS 서버 주소를 입력합니다. 서버·모드·기본 토픽은 시작 설정으로, 인증 토큰은 환경 변수로 관리합니다. 환경 변수로 토픽을 지정하면 `ntfy_topic` 값보다 우선합니다.
JSON 설정 API 및 DB 경고 정책에는 토픽과 토큰이 포함되지 않습니다. 이후 다시 모의 전송으로 돌아가려면 서버를 종료하고 `mode = "dry_run"`으로 실행합니다.

1. 스마트폰에 ntfy 앱을 설치하고 해당 서버와 토픽을 구독합니다.
2. 비공개 토픽은 구독 권한이 있는 계정으로 앱에서 인증합니다. 스마트폰의 앱 알림 권한도 확인합니다.
3. `--monitor` 화면의 **알림 전송 상태**에서 **테스트 알림**을 누르거나 아래 API를 호출합니다. 모니터 화면에 최근 전송 상태가 표시되며, 테스트 알림은 카메라 시작 전에 요청할 수 있습니다.
   [ntfy 스마트폰 구독 안내](https://docs.ntfy.sh/subscribe/phone/)

```bash
curl -X POST -H 'X-HabiSense: 1' http://127.0.0.1:5000/api/notifications/test
curl http://127.0.0.1:5000/api/notifications
```

## REST API와 5단계 연결

`--web`과 `--monitor`에 다음 API를 제공합니다. 성공은 `data`, 오류는 `error.code`와 `error.message`를 담은 JSON입니다.
변경 요청에는 `X-HabiSense: 1` 헤더가 필요합니다. 일반적인 잘못된 값은 HTTP 400, 변경 헤더 누락은 403, 전체 경고가 꺼진 상태의 테스트 알림 요청은 409입니다.

| 요청 | 반환값과 지원 옵션 |
| --- | --- |
| `GET /api/stats/today` | 오늘과 어제, 증감, 행동 및 시간대 집계. `date=YYYY-MM-DD`로 기준일을 선택합니다. |
| `GET /api/stats/weekly` | 최근 7일 또는 지정한 `start`~`end` 범위 |
| `GET /api/stats/monthly` | 최근 30일 또는 지정한 `start`~`end` 범위 |
| `GET /api/stats/hourly` | 하루 또는 지정 범위의 시각대별 집계 |
| `GET /api/events` | 이벤트와 각 `notification_status` |
| `GET /api/notifications` | 자동·테스트 알림의 전송 상태와 실패 이유 |
| `GET /api/settings` | 경고 정책과 비밀 값이 없는 연결 설정 |
| `PATCH /api/settings` | 일부 경고 정책을 갱신하고 SQLite에 저장 |
| `POST /api/notifications/test` | 테스트 알림을 큐에 등록하고 HTTP 202와 알림 ID 반환 |

통계와 목록에서 `habit_type`으로 필터링할 수 있습니다. `start`, `end`는 한국 시간 기준 포함 날짜입니다.
이벤트와 알림 목록은 `page`(기본 1), `per_page`(기본 25, 최대 100)를 지원합니다. 통계는 한 번에 최대 366일을 조회합니다.
`PATCH /api/settings`에서는 `enabled`, `cooldown_seconds`, 행동별 `enabled`와 `threshold_seconds`를 바꿀 수 있습니다.
임계값은 0.5~600초, 쿨다운은 0~3600초를 허용합니다. 새 DB에는 TOML 정책을 사용하고, API로 저장한 정책은 재실행 후에도 적용합니다.

```bash
curl -X PATCH http://127.0.0.1:5000/api/settings \
  -H 'X-HabiSense: 1' -H 'Content-Type: application/json' \
  -d '{"face_touching":{"enabled":false},"cooldown_seconds":45}'
```

5단계 대시보드는 위 API에서 기간별 차트, 이벤트 목록과 최신 알림을 가져올 수 있습니다. 기존 `/api/camera/status`, `/api/camera/start`, `/api/camera/stop`과
`/api/habits/settings`는 실시간 상태와 감지 설정에 사용합니다. `database.statistics.HabitStatistics`와 `history()`는 Flask 밖에서도 쓸 수 있습니다.

## 수정·추가 파일

| 역할 | 파일 |
| --- | --- |
| 실행과 장치 연결 | `app/main.py`, `app/status.py`, `app/camera_test.py`, `app/stage4.py`, `app/stage4_demo.py` |
| 설정과 기존 이벤트 | `config/default.toml`, `config/alerts.py`, `detection/base.py`, `detection/habits.py`, `detection/habit_events.py` |
| SQLite와 전송 | `database/schema.sql`, `database/storage.py`, `database/notifications.py`, `database/statistics.py`, `notifications/__init__.py`, `notifications/ntfy.py` |
| API와 알림 화면 | `web/__init__.py`, `web/camera_test.py`, `web/stage4.py`, `web/templates/habit_test.html`, `web/static/notifications.js` |
| 검증과 문서 | `tests/test_stage4.py`, `README.md`, `docs/stage4.md`, `docs/architecture.md`, `docs/habit-test.md` |

## 검증

```bash
MPLCONFIGDIR=/tmp/ai-habit-monitor-matplotlib .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m compileall -q main.py app camera config database detection notifications web tests
.venv/bin/python -m pip check
node --check web/static/notifications.js
.venv/bin/python main.py --stage4-demo
```

기존 38개와 4단계 신규 24개를 포함해 62개가 통과했습니다. 테스트는 임시 SQLite, 합성 좌표·이벤트, 가짜 카메라와 Flask 클라이언트, Mock HTTPS를 사용합니다.
실제 카메라 감지 정확도, 장시간 성능, 실제 ntfy 서버와 스마트폰 사이의 수신은 현장 확인 항목입니다.
