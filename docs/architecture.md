# 전체 구조와 구현 순서

## 현재 5-1단계 범위

기본 CLI와 Flask 상태 API는 설정과 구현 상태를 조회합니다. `main.py --camera-test`는
USB 카메라와 관절을 표시하고, `main.py --habit-test`는 동일한 처리 루프에서 시간 기반
습관 판정과 메모리 세션 통계를 추가합니다. `main.py --monitor`는 여기에 영구 기록과
경고를 연결합니다. `main.py --dashboard`는 동일한 작업과 REST API를 반응형 화면으로 제공하며
카메라·감지·알림 설정도 보존합니다. `--dashboard --demo`는 합성 좌표와 별도 임시 DB를 사용합니다.
`main.py --web`에서 카메라 없이 기록 API를 사용할 수 있습니다. [통합 실행과 메뉴](user-guide.md)

추적 모듈은 호출자가 전달한 프레임을 처리합니다. 시작할 때 선택한 모델의 크기와 SHA-256을
검사합니다. 동작과 검증 범위는 각 모드의 안내에 있습니다. [추적 API](tracking.md) · [카메라 테스트](camera-test.md) · [습관 감지 테스트](habit-test.md) · [SQLite와 ntfy](stage4.md)

## 데이터 흐름

```text
[테스트 모드] USB/OpenCV 어댑터 (Raspberry Pi/Picamera2는 후속)
    → [2단계] Frame: uint8 배열, RGB/BGR, 촬영 단조 timestamp_ms
    → 종횡비 유지 최대 640×480 축소
    → RGB: MediaPipe Pose Lite·Hand VIDEO → BGR: OpenCV FaceDetectorYN (YuNet 기본)
    → TrackingResult: 신체·손 관절, 손 좌우, 얼굴 박스·5점·검출 점수, 타임스탬프
       ├─ 관절·스켈레톤·FPS → 최신 JPEG → Flask MJPEG → 브라우저
       └─ [습관 모드] 시간 창·특징 → 습관별 판정과 중복 억제
          → LiveHabitEvent → 메모리 세션 통계와 Flask 상태 API
          → [모니터·대시보드] SQLite 저장 → 기록·통계 API → 통합 화면
              └─ 전송 큐 → 별도 작업 → Dry Run 또는 ntfy HTTPS

Flask → SQLite 조회 → Asia/Seoul 기준 날짜별·시간대별 통계
```

카메라 프레임을 저장하는 기능은 없습니다. 추적기는 프레임 기록을 쌓지 않고,
활성 모델의 VIDEO 추적 상태만 유지합니다. 모든 활성 작업은 같은 프레임·타임스탬프를 처리합니다.
습관 분석기는 시간과 표본 개수가 제한된 버퍼에 행동별 특징을 유지합니다.

## 모듈 책임

| 모듈 | 현재 제공 | 후속 책임 |
| --- | --- | --- |
| app | CLI, 카메라 작업, 영구 이벤트 기록, 대시보드와 알림 구성 | 동의 기반 학습 데이터 수집 |
| config | TOML, 카메라·추적 설정, 행동별 임계값과 경고 정책 검증 | 학습 분류기 활성 설정 |
| camera | Camera Protocol, Frame, DisabledCamera, USB/V4L2 어댑터 | Picamera2 어댑터 |
| detection | MediaPipe Tasks와 YuNet 추적, 다리·얼굴 분석, 상태와 메모리 이벤트 | 학습 특징과 분류기 비교 |
| database | 스키마 마이그레이션, 이벤트·알림·설정 저장, 기간별 집계 | 학습 결과 연동 |
| notifications | Dry Run과 HTTPS 전송, 결과와 재시도 판단 | 전용 앱 알림 연동 |
| web | 통합 화면, REST API, 카메라·습관 테스트, 로컬 MJPEG와 CSV | 앱 접근 인증과 연결 |
| models | 공식 출처·버전·해시 manifest, 라이선스, 로컬 파일 검사 | 실제 모델 로딩 확인 |
| tests | 합성 관절·이벤트, 장치 대역, 임시 SQLite, Flask·Mock 전송 테스트 | Pi 실영상 사용자 검증 |

`camera`, `detection` import는 장치나 모델을 초기화하지 않습니다.
추적기 `start()` 또는 `with`에서만 로컬 모델을 검증·로드하고, `close()`에서 정리합니다.
Flask 앱 팩토리는 추론을 시작하지 않습니다. 추후 감지 작업과 웹 서버의 수명주기를
분리해야 합니다. 현재 테스트 모드는 자동 재로딩 없이 단일 프로세스·단일 작업 스레드로 실행하며,
여러 브라우저가 최신 JPEG만 공유합니다. 다른 서버 프로세스의 중복 장치 접근은 조정하지 않습니다.

## 추적 API와 결과 규약

`mediapipe.tasks.python.vision`을 사용하고 `mp.solutions`는 사용하지 않습니다.
설치된 1.2.3의 옵션과 메서드 시그니처를 확인했습니다. `VIDEO` 모드는 동기식으로
처리하며 단조 증가 밀리초 타임스탬프를 요구합니다. 콜백·프레임 유실 관리를 수반하는
`LIVE_STREAM`은 이번에 사용하지 않습니다.

한 사람만 있는 환경에서 Pose 1명, Hand 2개, Face 1명을 처리합니다.
기본 얼굴 모델은 OpenCV `FaceDetectorYN`으로 실행하며 통과한 검출 중 점수가 가장 높은 얼굴을 사용합니다.
`--face-backend mediapipe`를 선택하면 기존 Face Landmarker의 VIDEO 모드를 사용합니다.
Holistic과 달리 개별 결과의 사람 간 연결은 제공하지 않습니다. 작업을 순차 실행하며
Hand·Face를 끄거나 입력 해상도를 낮출 수 있습니다. Holistic 대비 자원·정확도 우위나
Raspberry Pi 5의 FPS·RAM 목표 달성은 측정하지 않았습니다.

좌표는 영상 정규화 xyz이며 가시성·존재 확률이 없으면 None을 보존합니다.
다른 모델 사이의 z 또는 world 좌표는 원점이 달라 직접 거리를 계산하지 않습니다.
미검출은 빈 결과이며, 지난 좌표를 현재 결과에 복사하지 않습니다.
추론 오류가 발생하면 전체 모델을 닫고 새 세션에서 시작합니다.

## 이벤트와 통계 설계

- 3단계는 `leg_shaking`, `nail_biting`, `face_touching`에 좌우 구분을 기록합니다.
- `LiveHabitEvent`는 진행·종료·관측 불가 상태를 나타냅니다. 시작·감지·종료는 UTC 시각이고 관측 지속 시간은 단조 시계로 계산합니다.
- `repetition_count`는 관측된 떨림 주기입니다. 발생 건수와 따로 집계합니다.
- 초기 SQLite의 `leg_shaking`과 `hand_to_face` 기록은 마이그레이션에서 기존 종류를 보존합니다.
- 통계는 `Asia/Seoul` 일 경계를 UTC 조회 범위로 변환하고 시작일에 이벤트를 집계합니다.

SQLite는 표준 `sqlite3`를 사용합니다. 초기화는 이전 행을 보존하며 버전 변경과 데이터 복사를 한 트랜잭션에 담습니다.
알림은 이벤트의 고유 키로 중복을 막고 전송 결과를 별도로 기록합니다.

## 다음 작업

1. 사용자가 Pi에서 모델 로딩과 USB 입력, 웹 표시, 좌우 관절 신뢰도, 동작별 판정을 확인합니다.
2. 실제 FPS와 CPU·메모리·지연을 관찰하고 카메라 구도에 맞춰 임계값을 조정합니다.
3. 동의 기반 학습 분류기와 앱 연결 요구사항을 검토합니다.

실제 장치·영상 검증은 이번 작업에 포함하지 않았습니다.
