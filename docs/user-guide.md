# HabiSense 사용자 안내서

HabiSense는 Raspberry Pi 5의 USB 카메라에서 신체·손은 MediaPipe로, 얼굴은 YuNet으로 추적해 좌우 다리 떨기, 손톱 물어뜯기 의심 행동, 얼굴 만지기를 관측합니다. Flask 화면에서 실시간 상태와 SQLite 기록을 보고, 설정한 시간 이상 지속되는 행동의 알림을 보낼 수 있습니다.

## 실행과 종료

새 Pi에서는 [설치 절차](../README.md#raspberry-pi-5-설치-및-실행)를 한 번 진행합니다. 설치 폴더에서 다음 명령을 실행하거나 바탕화면의 **HabiSense** 아이콘을 더블클릭합니다.

```bash
./start.sh         # 실제 기록을 사용하는 통합 모드
./stop.sh          # 실행 중인 서버 종료
./start.sh --demo  # 별도의 임시 DB, 합성 입력, 모의 전송
```

VS Code Remote SSH의 **포트** 탭에서 Pi의 포트 **5000**을 전달하고 노트북 브라우저에서 `http://127.0.0.1:5000/`을 엽니다. 휴대폰 화면 크기에도 맞춰 표시됩니다. 서버는 Pi의 `127.0.0.1:5000`에 바인딩됩니다. 포트 전달이 다른 로컬 포트를 선택했다면 VS Code에 표시된 접속 주소를 사용하세요.

실제 모드에서는 **실시간 모니터링 → 카메라 시작**을 눌러야 장치를 엽니다. 카메라를 연결하지 않은 상태에서도 습관 통계, 기록과 설정을 볼 수 있습니다. 대시보드의 **중지** 버튼은 카메라를 정리합니다. 브라우저 탭을 닫아도 서버가 계속 실행되므로 서버 종료에는 `./stop.sh`를 사용하세요.

데모는 상단에 **데모 모드**를 표시합니다. 실행할 때 최근 30일의 합성 기록을 임시 SQLite DB에 준비합니다. **가상 시작**은 시간에 따라 바뀌는 합성 관절 좌표를 보내며 영상 영역에는 실제 카메라 미연결 안내가 표시됩니다. 알림은 Dry Run으로 기록됩니다. **설정 → 데모 기록 지우기**는 확인 후 현재 데모의 습관 기록과 알림을 비웁니다. 설정은 데모 세션 동안 유지되며 임시 DB는 서버 종료 때 정리됩니다.

기존 `--camera-test`, `--habit-test`, `--monitor`, `--web`, `--init-db`, `--stage4-demo`도 사용할 수 있습니다. 테스트 서버는 동일한 포트를 사용하므로 한 번에 하나만 실행합니다.

## 화면에서 할 수 있는 일

| 메뉴 | 주요 동작 |
| --- | --- |
| **대시보드** | 오늘 전체·행동별 건수와 지속 시간, 어제 대비 변화, 최근 7일 차트, 오늘의 행동별 비율, 최근 기록과 카메라·추적·알림 상태 확인 |
| **실시간 모니터링** | 시작·중지, 라이브 영상과 스켈레톤·손·얼굴 관심 구역 표시, FPS·입력 크기·좌우 진단, 행동별 현재 지속 시간·오늘 건수·세션 건수 확인 |
| **습관 통계** | 오늘·최근 7일·최근 30일·사용자 지정 기간 조회, 습관 필터, 날짜별·시간대별 차트와 좌우 다리·지속 시간 비교 |
| **기록 및 알림** | 시작일·종료일·습관 필터, 정렬과 페이지 이동, CSV 내보내기, 전송 결과와 실패 사유 확인 |
| **설정** | 장치, 해상도, FPS, 행동별 감지·민감도, 확정 시간, 고급 임계값, 경고 시간·쿨다운, ntfy와 테스트 알림 |

영상의 스켈레톤·얼굴·손 표시를 끄더라도 추적과 감지는 계속됩니다. 영상 표시 설정은 서버의 공유 스트림에 적용되며, **디버그 정보**를 열면 좌우 다리의 가시성·존재 확률, 반복 주파수와 손끝–입 주변 거리를 확인할 수 있습니다. **세션 통계 초기화**는 화면의 세션 집계를 초기화합니다. 과거 SQLite 기록은 계속 조회할 수 있습니다.

통계의 시간대는 `Asia/Seoul`입니다. 이벤트의 시작 날짜와 시간대에 전체 관측 지속을 집계합니다. 기록이 없는 날짜에는 0이 표시됩니다. CSV는 현재 필터와 정렬을 반영한 전체 기록을 UTF-8로 내려받으며, 별도의 영상 파일을 만들지 않습니다.

## 설정 저장과 적용 시점

실제 모드의 기본 DB는 `data/habits.sqlite3`입니다. `--config config/local.toml`로 DB 경로와 초기 사전값을 지정할 수 있습니다. 화면에서 저장한 카메라·습관 감지·경고 설정은 SQLite에 보존됩니다.

- **카메라 입력과 습관 감지**는 다음 카메라 시작부터 적용합니다. 동작 중이라면 중지 후 다시 시작합니다. 기본 입력 요청은 640×480과 15 FPS이며 추론용 출력은 최대 640×480입니다. USB 드라이버가 요청과 다른 입력 모드를 선택할 수 있으므로 실제 입력 크기를 확인하세요.
- **행동별 민감도**는 0.75~1.25입니다. 값을 높이면 다리의 최소 진폭이 낮아지거나 입 거리·얼굴 관심 구역의 허용 범위가 넓어집니다. 고급 임계값은 상황을 먼저 재현하고 하나씩 조정합니다. **기본값 복원**은 처음 불러온 감지 설정을 복원합니다.
- **경고 정책과 전송 설정**은 저장 시 적용합니다. 초기 경고 기준은 다리 5초, 손톱 물어뜯기 의심 행동 2초, 얼굴 만지기 3초, 같은 습관 쿨다운 30초입니다.

## 스마트폰 ntfy 연동

새 설치에서는 `https://ntfy.sh`의 공개 토픽 `habisense`로 전송하도록 초기 설정되어 있습니다. 알림 메시지를 비공개로 유지하려면 접근 권한이 제어된 토픽으로 바꾸세요. **Dry Run**을 선택하면 전송 시도가 로컬에 `mocked`로 기록됩니다.

1. 접근 권한이 설정된 ntfy 토픽을 준비하고 스마트폰 앱에서 같은 서버와 토픽을 구독합니다.
2. 대시보드의 **설정 → 알림 전송**에서 HTTPS 서버와 토픽을 입력하고 전송 모드에서 **ntfy**를 선택합니다. 토픽을 환경 변수 `HABISENSE_NTFY_TOPIC`으로 전달할 수도 있습니다. 화면에서 입력한 토픽은 로컬 DB에 저장되며 이후 API에는 설정 여부만 표시합니다.
3. 인증이 필요한 경우 Pi의 실행 환경에 `HABISENSE_NTFY_TOKEN`을 지정합니다. 토큰은 서버 시작 시 불러오며, 전송할 서버 주소를 `config/local.toml`의 `[notifications].ntfy_server`에 지정합니다. 토큰은 화면·API·DB에 저장되지 않습니다.
4. **전체 알림 사용** 상태에서 **테스트 알림**을 누르고 **마지막 전송 결과**와 스마트폰의 수신을 비교합니다. `sent`는 ntfy가 HTTP 요청을 접수했다는 의미입니다. 응답 유실은 `uncertain`으로 기록하며 같은 요청을 다시 보내지 않습니다.

[ntfy 게시 및 인증 안내](https://docs.ntfy.sh/publish/) · [스마트폰 구독 안내](https://docs.ntfy.sh/subscribe/phone/) · [프로젝트의 상세 설정과 실패 처리](stage4.md)

## 시스템 흐름과 파일 구조

```text
USB / OpenCV → MediaPipe·YuNet → HabitMonitor → SQLite → 통계·기록 API → 대시보드
                             └─ 관측 지속 기준 → 알림 전송 큐 → Dry Run / ntfy
최신 프레임 한 장 → 관절·관심 구역 오버레이 → 로컬 MJPEG
데모 합성 좌표 → 동일한 HabitMonitor 및 통계 흐름 → 데모 전용 임시 DB
```

| 경로 | 역할 |
| --- | --- |
| `main.py`, `app/main.py` | CLI 모드 분기 |
| `app/dashboard.py`, `app/dashboard_settings.py`, `app/dashboard_demo.py` | 구성과 수명주기, 설정 검증·저장, 합성 시나리오 |
| `app/camera_test.py`, `camera/` | 공유 카메라·추론 작업, USB 어댑터와 프레임 자료형 |
| `detection/` | MediaPipe·YuNet 추적과 오버레이, 특징 추출·행동 판정, 세션 이벤트 |
| `database/` | 스키마, 마이그레이션, 영구 기록과 통계, 알림 큐 |
| `app/stage4.py`, `notifications/` | 이벤트 기록과 재시작 복구, 별도 알림 작업과 HTTPS |
| `web/templates/dashboard/`, `web/static/dashboard*` | 화면, CSS, 그래프와 API 제어 |
| `web/dashboard.py`, `web/stage4.py`, `web/event_csv.py` | 대시보드·조회 API, CSV 인코딩 |
| `config/`, `models/`, `data/`, `logs/` | 기본 설정, 로컬 모델, SQLite 데이터, 로그 위치 |
| `tests/`, `docs/` | 자동 테스트와 사용·검증 문서 |

DB의 `habit_events`는 시작·감지·종료 시각, 행동·좌우, 관측 시간·진동, 점수와 상태를 저장합니다. 같은 이벤트 ID의 행을 갱신합니다. `notifications`는 이벤트 당 하나의 자동 경고와 각 테스트 알림의 전송 결과를 저장합니다. `alert_settings`는 경고 정책, `dashboard_settings`는 카메라·감지·전송 설정을 보존합니다. 데모는 같은 구조의 별도 임시 DB를 사용합니다. [스키마와 복구](stage4.md#저장과-복구)

## REST API

| 경로 | 용도 |
| --- | --- |
| `GET /health` | 버전, 카메라 작업 및 데모 여부 |
| `GET /api/camera/status`, `POST /api/camera/start`, `POST /api/camera/stop`, `GET /video_feed` | 장치·현재 행동 상태와 공유 영상 |
| `POST /api/habits/settings`, `POST /api/habits/reset` | 기존 세션 설정과 세션 통계 초기화 |
| `GET /api/stats/today`, `/api/stats/weekly`, `/api/stats/monthly`, `/api/stats/hourly` | 하루, 최근 7일·30일, 시간대와 사용자 지정 집계 |
| `GET /api/events`, `GET /api/events/export.csv`, `GET /api/notifications` | 정렬·필터 적용 기록과 CSV, 알림 이력 |
| `GET/PATCH /api/settings`, `POST /api/notifications/test` | 경고 정책과 테스트 알림 |
| `GET/PATCH /api/dashboard/settings`, `POST /api/dashboard/settings/reset` | 영구 설정과 감지 기본값 복원 |
| `GET/PATCH /api/dashboard/overlay`, `POST /api/dashboard/demo/reset` | 공유 영상 레이어와 데모 기록 초기화 |

통계·기록 조회에 `start`, `end`, `habit_type`을 사용할 수 있습니다. 단일 날짜 통계는 `date`를 받습니다. 기록 목록은 `order=asc|desc`, `page`, `per_page`를 받으며 CSV는 페이지 조건 없이 전체 필터 결과를 내보냅니다. 카메라·세션 변경은 `X-Camera-Test: 1`, 나머지 변경은 `X-HabiSense: 1`을 요구합니다. [응답 규약과 쿼리 예제](stage4.md#rest-api와-5단계-연결)

## 향후 확장

향후 별도 동의 기반 수집으로 물어뜯기 재연 30개와 기타 행동 30개를 확보하고, 촬영 세션과 가능한 경우 참가자를 기준으로 데이터 세트를 분리할 수 있습니다. 기존 `NailFeatures`·`NailClassifier`로 규칙과 로지스틱 회귀의 정밀도·재현율·F1·감지 지연을 비교할 수 있습니다. 전용 앱은 통계와 설정 API를 재사용할 수 있습니다. 휴대폰에서 직접 제어하는 단계에서는 인증과 연결 방식을 별도로 설계해야 합니다. [3단계 분류기 설명](habit-test.md#학습-분류기-준비)
