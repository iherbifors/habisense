# 습관지킴이 Habit-Guard (HabiSense)

**라즈베리파이 카메라로 무의식적인 습관을 감지하고 휴대폰으로 알려주는 AI 시스템**
2026 셈틀인의 날 · 국립목포대학교 컴퓨터공학과

다리 떨기, 손톱 물어뜯기, 얼굴 만지기를 Raspberry Pi 5와 USB 카메라 하나로 감지합니다.
영상은 기기 밖으로 보내지 않고, 습관이 일정 시간 이어질 때만 ntfy로 휴대폰 알림을 보냅니다.
모든 기록은 SQLite에 저장되고 웹 대시보드(홈 · 모니터링 · 리포트 · 설정)에서 확인합니다.

| 홈 | 모니터링 |
| --- | --- |
| ![홈](docs/screenshots/home.png) | ![모니터링](docs/screenshots/monitoring.png) |
| **리포트** | **설정 · 개발자 화면** |
| ![리포트](docs/screenshots/report.png) | ![설정](docs/screenshots/settings.png) |

### 핵심 구성

| 구분 | 내용 |
| --- | --- |
| 하드웨어 | Raspberry Pi 5 (4GB), USB 카메라 |
| AI 모델 | MediaPipe Pose Landmarker Lite (33점), Hand Landmarker (21점), OpenCV YuNet 얼굴 검출 (5점) |
| 판정 | 관절 좌표의 움직임 규칙 + 상태 관리(정상 → 후보 → 감지), 몸 크기 기준 정규화 |
| 서버 · 저장 · 알림 | Python 3.13, Flask, SQLite, ntfy |
| 캐릭터 | 리프(다리 떨기) · 토리(손톱 물어뜯기) · 포니(얼굴 만지기) — 습관이 감지되면 속상해하고, 목표를 지키면 기뻐합니다 |

- 발표 자료: [`docs/presentation/habisense-presentation.pptx`](docs/presentation/habisense-presentation.pptx)
- UI 변경 내역: [`docs/ui-v2.md`](docs/ui-v2.md)
- 얼굴 관심 구역, 손 관절 추적, 눈 사이 거리 정규화 아이디어는 Habit Guard 판넬을 참고했습니다. 외부 구현 코드는 사용하지 않았습니다.
- 모델 파일은 저장소에 포함하지 않습니다. `./install.sh`가 공식 주소에서 내려받고 SHA-256을 검사합니다. 출처와 라이선스는 [`models/README.md`](models/README.md)에 있습니다.

---

## HabiSense 상세 안내

**AI Habit Detection & Monitoring System**

Raspberry Pi 5와 USB 카메라로 좌우 다리 떨기, 손톱 물어뜯기 의심 행동, 얼굴 만지기를 관측합니다. 최종 통합 대시보드는 실시간 영상과 관절 상태, SQLite 기록, 한국 시간 기준 통계 및 ntfy 알림을 한곳에서 제공합니다.

## Raspberry Pi 5 설치 및 실행

Raspberry Pi OS 64비트(Trixie), ARM64, Python 3.13을 기준으로 합니다. ZIP에는 모델 네 개가 들어 있으며 최초 의존성 설치에는 인터넷 연결이 필요합니다. [Raspberry Pi OS 다운로드](https://www.raspberrypi.com/software/operating-systems/)

```bash
unzip HabiSense.zip
cd HabiSense
chmod +x install.sh start.sh stop.sh
./install.sh
```

`install.sh`는 필요한 OS 패키지와 고정 버전의 Python 의존성을 설치하고 모델 네 개의 SHA-256을 검사합니다. OS 패키지가 필요할 때는 `sudo`를 사용합니다. OS 패키지를 별도로 준비했다면 `./install.sh --skip-apt`를, 바탕화면 아이콘을 생략하려면 `./install.sh --no-desktop`을 실행합니다. 설치 폴더를 옮겼다면 `./install.sh --desktop-only`로 아이콘의 경로를 갱신하세요.

```bash
./start.sh --demo      # 합성 입력, 임시 DB와 모의 알림으로 확인
./stop.sh              # 데모를 종료한 뒤 일반 모드 실행
./start.sh             # 일반 모드
./stop.sh              # 백그라운드 서버 정상 종료
```

`start.sh`는 가상환경을 활성화한 뒤 기본 모델 세 개를 검증하고 백그라운드에서 Flask를 실행합니다. 기본 주소는 `http://127.0.0.1:5000`입니다. Raspberry Pi의 파일 관리자에서 프로젝트 폴더의 `HabiSense.desktop` 또는 설치 프로그램이 바탕화면에 만든 **HabiSense** 아이콘을 더블클릭하면 서버가 시작되고 브라우저가 열립니다. 실행 여부를 묻는 창에서는 **실행**을 선택하세요. 아이콘에서 시작할 때의 메시지는 `logs/desktop-launch.log`에, 서버 로그는 `logs/habisense.log`에 남습니다. 터미널에서 브라우저 실행을 생략하려면 `--no-browser`를 붙입니다.

VS Code Remote SSH에서는 터미널에서 `./start.sh`를 실행하고 **포트** 탭에서 Pi의 포트 **5000**을 전달합니다. VS Code에 표시된 로컬 주소를 브라우저로 엽니다. 같은 LAN에서 직접 접속하려면 Pi에서 `hostname -I`로 사설 IPv4를 확인한 뒤 `./start.sh --lan PI_IPV4`의 `PI_IPV4`를 해당 주소로 바꿔 실행합니다. 이 모드는 지정한 인터페이스에서 대시보드와 카메라·설정 제어를 인증 없이 제공하므로 신뢰하는 LAN에서만 사용하세요.

일반 모드를 처음 실행할 때 `data/habits.sqlite3`에 빈 저장소가 생성됩니다. 기존 설치에서는 저장된 기록과 설정을 계속 사용합니다. **실시간 모니터링 → 카메라 시작**을 눌러야 USB 카메라와 추적 모델이 열립니다. 브라우저 탭을 닫은 뒤에도 서버와 실행 중인 카메라 작업은 계속됩니다. 종료하려면 `./stop.sh`를 실행하세요.

데모는 30일간의 합성 기록을 별도의 임시 DB에 준비합니다. **가상 시작**은 합성 좌표로 실시간 상태를 바꾸며, 테스트 경고는 Dry Run으로 기록합니다. 데모의 변경 사항은 종료 시 폐기됩니다.

## 얼굴 탐지와 습관 판정

얼굴은 기본적으로 OpenCV `FaceDetectorYN`과 가변 입력 크기를 지원하는 `face_detection_yunet_2026may.onnx`로 탐지합니다. 영상에 얼굴 박스와 양쪽 눈·코끝·양쪽 입꼬리를 표시합니다. 두 눈을 잇는 축으로 기울기를 보정하고 눈 사이 거리로 정규화한 눈·코·입·볼·턱 관심 구역도 표시합니다. 볼과 턱 위치는 다섯 점으로 추정합니다. 신체와 손에는 기존 MediaPipe Pose Lite와 Hand Landmarker를 사용합니다. [OpenCV Zoo 공식 모델](https://github.com/opencv/opencv_zoo/tree/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet)

- **손톱 물어뜯기 의심 행동**은 손끝과 입꼬리 사이 선분의 거리, 같은 손끝의 연속 체류, 반복 방향 전환과 이동 속도를 조합해 판정합니다. 손바닥이나 여러 손끝으로 입을 가린 것으로 추정되는 패턴을 걸러냅니다. 입술 벌어짐은 MediaPipe 비교 모드에서만 사용합니다.
- **얼굴 만지기**는 같은 손끝이 같은 관심 구역에 충분히 오래 머무르는지 봅니다. 같은 손의 입 주변 동작이 손톱 물어뜯기 의심으로 판정되면 얼굴 만지기 건과 중복 집계하지 않습니다.
- 얼굴을 찾지 못하거나 YuNet 점수가 기본값 0.90에 못 미치면 얼굴 관련 판정을 보류합니다. 유효한 눈·입꼬리가 없거나 눈 사이 거리가 너무 짧은 경우에도 보류합니다.

기존 MediaPipe Face Landmarker의 478점과 입술 윤곽을 비교하거나 복구에 사용하려면 다음과 같이 실행합니다. `--face-backend mediapipe`는 `--camera-test`, `--habit-test`, `--monitor`에도 사용할 수 있습니다. `--face-backend yunet`으로 기본 모델을 명시할 수 있습니다.

```bash
.venv/bin/python -m detection.model_assets --download --tasks pose hand face
.venv/bin/python main.py --dashboard --face-backend mediapipe
```

한 사람을 기준으로 설계했습니다. 여러 사람이 화면에 있으면 점수가 가장 높은 유효 얼굴이 바뀔 수 있습니다. 가림이나 옆얼굴에선 관측이 끊길 수 있으며 2D 거리는 치아와 손톱, 손과 피부의 실제 접촉을 확인할 수 없습니다. [탐지 원리와 초기값](docs/habit-test.md)

## 대시보드 기능

| 메뉴 | 기능 |
| --- | --- |
| 대시보드 | 오늘의 건수·지속 시간, 어제 대비, 최근 7일 추이, 습관 비율, 최근 기록과 연결 상태 |
| 실시간 모니터링 | MJPEG, 신체·손 좌표와 얼굴 박스·5점·관심 구역, 좌우 다리 진단, 관측 지속·오늘 및 세션 건수, 시작과 중지 |
| 습관 통계 | 오늘·7일·30일·지정 기간 차트, 시간대별 분포, 좌우 비교, 평균·최장 지속 |
| 기록 및 알림 | 날짜·습관 필터, 정렬, 페이지 이동, CSV, 알림 결과와 실패 사유 |
| 설정 | 장치·해상도·목표 FPS, 행동별 민감도, 고급 임계값, 영구 경고 정책, ntfy 전송과 테스트 |

카메라와 감지 설정은 저장 후 카메라를 다시 시작하면 적용됩니다. 기본 입력 요청은 640×480, 15 FPS입니다. 기본 DB는 `data/habits.sqlite3`이며, 코드에서 영상과 사진을 파일로 저장하지 않습니다. 세션 통계 초기화는 저장된 습관 기록을 유지합니다. [사용 안내와 API 목록](docs/user-guide.md)

### 알림

초기 알림은 `https://ntfy.sh`의 `habisense` 토픽에 전송하도록 활성화되어 있습니다. 공개 토픽은 이름을 아는 누구나 메시지를 읽거나 게시할 수 있습니다. 습관 알림을 사용하기 전에 **설정 → 알림 전송**에서 접근 권한이 설정된 서버와 토픽으로 바꾸세요. 모의 전송으로 전환하려면 **Dry Run**을 선택합니다. 기존 설치에서 웹으로 저장한 설정은 계속 우선합니다. 인증 토큰은 실행 환경의 `HABISENSE_NTFY_TOKEN`에, 해당 서버는 시작 시 읽는 TOML의 `[notifications].ntfy_server`에 지정합니다. [스마트폰 연동 절차](docs/user-guide.md#스마트폰-ntfy-연동)

### 기존 실행 옵션

```bash
.venv/bin/python main.py                    # 설정 및 구현 상태
.venv/bin/python main.py --camera-test      # 관절 추적과 진단
.venv/bin/python main.py --habit-test       # 습관 감지와 세션 통계
.venv/bin/python main.py --monitor          # 4단계 영구 기록 및 경고
.venv/bin/python main.py --web              # 카메라 없는 상태·기록 API
.venv/bin/python main.py --init-db          # DB 초기화 또는 마이그레이션
.venv/bin/python main.py --stage4-demo      # 4단계 임시 DB 결과를 JSON으로 확인
```

개별 설정은 `config/default.toml`을 `config/local.toml`로 복사해 수정하고 `./start.sh --config config/local.toml`로 실행합니다. TOML의 `ntfy_topic`은 환경 변수 `HABISENSE_NTFY_TOPIC`으로 재정의할 수 있습니다. 대시보드에서 저장한 값은 시작 설정의 기본값보다 우선합니다. 기존 명령줄 옵션에도 `--config`를 사용할 수 있습니다.

## 프로젝트 구조

```text
ai-habit-monitor/
├── main.py                 # 명령줄 실행 진입점
├── install.sh, start.sh, stop.sh, HabiSense.desktop
├── app/                    # CLI, 카메라 작업, 대시보드 구성, 알림과 합성 입력
│   ├── camera_test.py
│   ├── dashboard.py
│   ├── dashboard_demo.py
│   ├── dashboard_settings.py
│   └── stage4.py
├── camera/                 # USB/OpenCV 입력과 프레임 자료형
├── config/                 # TOML, 카메라·감지·알림 설정 검증
├── detection/              # YuNet·MediaPipe 추적, 습관 분석, 이벤트, 영상 오버레이
├── database/               # SQLite 스키마, 호환 마이그레이션, 통계와 알림 기록
├── notifications/          # Dry Run, ntfy HTTPS, 응답 처리
├── web/
│   ├── dashboard.py        # 메뉴와 영구 설정 API
│   ├── camera_test.py      # 기존 카메라·세션 API 및 MJPEG
│   ├── stage4.py           # 통계, 기록, 알림 REST API
│   ├── templates/          # 통합 대시보드 및 이전 테스트 화면
│   └── static/             # 로컬 CSS와 JavaScript 차트
├── models/                 # YuNet·MediaPipe 모델, 공식 출처·무결성 정보
├── data/, logs/            # 로컬 DB와 로그 위치
├── tests/, docs/           # 자동 테스트와 문서
├── requirements.txt, requirements.lock.txt
└── step1_prompt.md … step6_prompt.md
```

카메라 프레임은 YuNet·MediaPipe 추적과 습관 분석을 거치며, SQLite에는 필요한 이벤트 메타데이터만 기록합니다. 통계와 기록은 Flask API로 읽으며, 브라우저 영상은 메모리에 있는 최신 JPEG를 공유합니다. 알림 작업은 카메라 처리와 별도로 동작합니다. [구조와 모듈 설명](docs/architecture.md) · [DB 스키마와 복구](docs/stage4.md)

## 환경과 검증

OpenCV 5.1.0과 기존 라이브러리 버전을 사용합니다. 설치 스크립트는 `requirements.txt`와 `requirements.lock.txt`를 함께 적용합니다. 모델 검사는 파일 크기와 SHA-256을 확인하며 추적기도 모델을 열기 전에 다시 검사합니다. [환경 기록](docs/environment.md) · [모델 출처와 해시](models/README.md)

```bash
MPLCONFIGDIR=/tmp/ai-habit-monitor-matplotlib .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip check
.venv/bin/python -m detection.model_assets --tasks pose hand yunet face
```

배포 ZIP에는 소스, 웹 UI, 네 모델, manifest와 라이선스, 초기 설정, 설치·실행 파일 및 문서가 들어 있습니다. 운영 SQLite와 로컬 설정, 가상환경, 캐시, 실행 로그는 새 기기에서 독립적으로 관리합니다.
