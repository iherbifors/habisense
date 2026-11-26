# 2단계 관절 추적 모듈

이 문서는 2단계 추적 모듈의 초기 구현 기록입니다. 이후 기존 추적기를 재사용하는
USB 카메라 어댑터와 `main.py --camera-test`를 추가했습니다.
현재 실행 방법·검증 범위는 [카메라 테스트 안내](camera-test.md)를 참고하세요.
아래의 카메라 미구현·테스트 12개 등의 설명은 초기 2단계 시점의 기록입니다.

5-1단계의 `TrackingConfig()`는 YuNet을 기본으로 사용합니다. `TrackingResult.face`에
`YuNetFace`의 박스, 양쪽 눈, 코끝, 양쪽 입꼬리, 검출 점수를 반환합니다. 좌표는 영상 크기로
정규화되며 YuNet은 깊이를 제공하지 않습니다. `TrackingConfig(face_backend="mediapipe")`를
선택하면 아래에 설명한 `FaceLandmarks` 결과를 사용합니다. [모델 준비](../models/README.md)

## 범위와 상태

기존 `.venv`를 그대로 사용했습니다. 패키지를 설치하거나 업그레이드하지 않았습니다.
MediaPipe 1.2.3, opencv-contrib-python 5.1.0.95, NumPy 2.5.5,
Flask 3.1.3의 import와 `pip check`가 통과했습니다.
실제 설치 목록은 `requirements.lock.txt`입니다.

카메라 입력을 받지 않는 추적 모듈을 구현했습니다. 습관 판단, 이벤트 저장 루프,
알림, 통계는 이번 범위에 포함하지 않습니다. `main.py`는 상태 출력 등 기존 명령을
유지하며 추론을 자동으로 시작하지 않습니다. 카메라 설정도 계속 비활성만 허용합니다.

## 모델 선택과 리소스 고려

| 기준 | Holistic Landmarker | 개별 Pose / Hand / Face Landmarker (선택) |
| --- | --- | --- |
| API | 설치 버전에도 Tasks Holistic API가 있음 | 설치 버전의 옵션·메서드 시그니처 확인 |
| 결과 연결 | 하나의 파이프라인이 신체·손·얼굴을 연결 | 같은 프레임·시각을 사용하되 사람 간 연결은 제공하지 않음 |
| 구성 | 통합 파이프라인 중심 | Pose Lite 선택, Hand·Face를 각각 끌 수 있음 |
| 리소스 | 통합 과정의 재사용 가능성이 있으나 실제 비교 미측정 | 모델을 순차 실행하고 불필요한 작업·출력을 끌 수 있음 |
| 안정성 고려 | 연결 관계가 필요한 경우 장점, Pi에서 동작 미검증 | 개별 Tasks의 명시적 수명주기·오류 정리·VIDEO 타임스탬프 관리 |

4GB Raspberry Pi 5에서 조절 가능한 구성을 우선해 개별 Tasks를 선택했습니다.
정확도나 속도가 Holistic보다 우수하다는 실측 결론은 아닙니다.
**한 사람만 화면에 있는 상황**을 전제로 Pose 1명, Face 1명, Hand 최대 2개를 설정합니다.
여러 사람이 나오면 서로 다른 사람의 손과 얼굴이 연결될 수 있으므로 다음 단계의
습관 판정에 그대로 사용하면 안 됩니다. 손의 좌우 라벨도 모델 예측이며 고정된 추적 ID가 아닙니다.

CPU, 동기식 `VIDEO` 모드이며 한 프레임을 Pose → Hand → Face 순으로 처리합니다.
세 모델은 활성화된 동안 모두 메모리에 유지됩니다. 순차 실행만으로 상주 모델 메모리가
줄어드는 것은 아닙니다. 다운로드 파일 총 크기 약 17.4MB는 실행 RAM 사용량이 아닙니다.
마스크·표정 계수·얼굴 변환 행렬은 껐습니다. 입력은 종횡비를 유지해 최대 640×480으로
축소하고 확대하지 않습니다. 640×480 RGB 배열 하나는 약 0.88MiB이며, 실제 실행에는
입출력 배열·복사·추론 텐서·런타임 등의 추가 메모리가 필요합니다.

해상도와 Hand·Face 활성화는 `TrackingConfig`로 조절합니다.
4GB 내 동작, 목표 FPS, CPU 부하·온도·지연은 아직 측정하지 않았습니다.
이번에는 프레임 건너뛰기나 지난 좌표의 보간을 도입하지 않았고, 모든 활성 작업은 같은 시각의
프레임을 처리합니다. 리소스 조정은 실제 장치 측정 후 결정해야 합니다.

## 코드 위치

| 파일 | 책임 |
| --- | --- |
| `camera/frame.py` | `Frame`, RGB/BGR, USB·Raspberry Pi·비활성 백엔드 이름 |
| `camera/base.py` | 카메라의 open / read_frame / close 규약 |
| `config/tracking.py` | 모델 경로, 해상도 제한, 작업 활성화, 신뢰도 설정 |
| `detection/landmarks.py` | 프레임별 불변 좌표 자료형과 `LandmarkTracker` 인터페이스 |
| `detection/conversion.py` | MediaPipe 결과 → 내부 좌표 변환 (AI 의존성 없음) |
| `detection/tracker.py` | 명시적 모델 로딩, 전처리, 순차 VIDEO 추론, 자원 정리 |
| `detection/geometry.py` | 유효 좌표 필터, 2D 거리와 손·입 접근 거리 계산 |
| `detection/model_assets.py` | 명시적 모델 다운로드, 크기·SHA-256 검사 |
| `models/manifest.json` | 공식 출처·버전·해시·라이선스 |
| `tests/test_tracking.py` | 카메라·실제 모델 추론 없는 합성 테스트 |

## 추출하는 좌표

- Pose 33개: 코, 눈 주변, 귀, 입 양끝, 좌우 어깨·팔꿈치·손목,
  엄지·검지·새끼손가락의 대표점, 엉덩이·무릎·발목·뒤꿈치·발끝.
  어깨와 엉덩이를 이용해 상체를 표현하며 별도의 척추 관절은 생성하지 않습니다.
- Hand: 손마다 21개. 손목, 엄지 CMC/MCP/IP/끝,
  나머지 손가락 각각 MCP/PIP/DIP/끝. 최대 2개 손의 좌우 라벨과 분류 확률을 보존합니다.
  좌우를 알 수 없으면 `unknown`이며, 같은 라벨의 손을 임의로 덮어쓰지 않습니다.
- Face: 공식 인덱스로 478개 좌표, 전체 좌표의 2D 경계(`bounds`),
  입술 안쪽·바깥쪽 윤곽 40개(`mouth`).

모든 점에 `x`, `y`, `z`를 저장합니다. Pose의 `visibility`, `presence`를 보존하고,
Hand·Face처럼 값이 제공되지 않으면 `None`으로 유지합니다. 손 좌우 분류 확률을
관절 신뢰도로 대신하지 않습니다. 원시 좌표는 보존하되 `is_usable()`로 낮은 가시성·존재
확률과 화면 밖 점을 제외할 수 있습니다. NaN·무한대 좌표는 오류로 처리합니다.

`x`, `y`는 영상 너비·높이 기준 정규화 좌표입니다. `z`는 모델마다 원점이 다른 상대 깊이입니다
(Pose는 엉덩이 중심, Hand는 손목, Face는 머리 중심). 미터 단위의 실제 거리가 아닙니다.
별도 모델의 world 좌표도 공통 원점이 아니므로 이번 인터페이스에서는 노출하지 않습니다.
손과 얼굴 간 거리는 같은 영상 평면에서 `x×width`, `y×height`를 사용해 종횡비를 보정한
**픽셀 거리**로 계산합니다. 이 값만으로 실제 접촉·습관을 판정하지 않습니다.
결과의 `image_size`는 축소 후 크기이므로 해상도를 바꾸면 픽셀 거리 기준도 달라집니다.

## 호출과 수명주기

모듈 import와 객체 생성에는 카메라나 모델, NumPy·OpenCV·MediaPipe 로딩이 필요하지 않습니다.
`start()` / `with`에서만 로컬 모델의 크기와 해시를 확인하고 모델을 로딩합니다.
모델이 없으면 안내 오류를 반환하며 자동으로 네트워크에 접속하지 않습니다.
[모델 준비 절차](../models/README.md)를 먼저 수행해야 실제 추론이 가능합니다.

다음 코드는 향후 입력 루프에서 호출하는 API 예시이며, 이번 작업에서는 실행하지 않았습니다.
`pixels`는 외부 어댑터가 전달한 uint8 H×W×3 배열, `captured_ms`는 촬영 시각입니다.

```python
from camera.frame import ColorSpace, Frame
from config.tracking import TrackingConfig
from detection.tracker import MediaPipeTracker
from detection.geometry import hand_to_mouth_distance

config = TrackingConfig(max_width=640, max_height=480)
with MediaPipeTracker(config) as tracker:  # 명시적으로 로컬 모델 로딩
    result = tracker.process(Frame(pixels, captured_ms, ColorSpace.BGR))
    left_knee = result.pose.get("left_knee")  # 미검출 시 None
    for hand in result.hands:
        distance_pixels = hand_to_mouth_distance(result, hand)  # 계산 불가 시 None
    # 다음 단계: result를 습관 판단기에 전달
```

모든 결과는 `timestamp_ms`와 `image_size`, Pose 사전, Hand 튜플, Face 또는 `None`,
활성 작업 목록을 포함합니다. 미검출은 빈 사전·튜플·`None`으로 표현하며 이전 프레임의
좌표를 재사용하지 않습니다. 비활성 작업과 미검출은 `enabled_tasks`로 구별합니다.
문제가 있는 입력이나 모델 실행 실패를 정상적인 미검출로 숨기지 않고 예외로 보고합니다.

입력 타임스탬프는 하나의 세션에서 동일한 단조 시계 기준의 정수 밀리초를 사용하고
반드시 증가해야 합니다. 향후 어댑터는 `time.monotonic_ns() // 1_000_000` 등의 촬영 시각을
기록하고 중복 밀리초 프레임을 건너뛰어야 합니다. UTC 이벤트 시각과는 구별합니다.
각 모델에 같은 프레임·타임스탬프를 전달하며, 중복·역순 입력은 추론 전에 거부합니다.

한 인스턴스에는 한 입력 스트림과 한 호출자만 사용합니다. `process()`가 끝나기 전
입력 배열을 수정하면 안 됩니다. 모델의 일부만 프레임을 처리한 뒤 실패하면 전체 작업을
닫습니다. 새 세션은 `start()` 또는 새 `with`로 다시 만들고, 내부 VIDEO 상태도 초기화합니다.
종료·초기화 실패 시 생성된 모든 작업에 `close()`를 호출합니다.
추적기 자체에는 프레임 기록을 쌓지 않습니다. 다음 단계에서 타임스탬프가 있는 결과를
고정 길이 버퍼에 넣어 프레임 간 속도·주기 등을 계산할 수 있습니다.

## 카메라 어댑터 경계

현재 구현은 `DisabledCamera`뿐입니다. USB/OpenCV와 Raspberry Pi/Picamera2는
`CameraBackend` 이름과 같은 `Camera` 인터페이스를 사용하도록 준비했으며,
이번 단계에는 실제 장치를 여는 구현이나 장치 선택 CLI를 추가하지 않았습니다.
향후 어댑터는 `read_frame()`으로 `Frame` 또는 입력 종료 시 `None`을 반환합니다.
`None`은 추론기에 전달하지 않고 입력 루프에서 처리합니다.
OpenCV의 BGR, Picamera2의 실제 출력 포맷을 확인해 `color_space`를 명시해야 합니다.
좌표와 좌우 라벨은 전달된 영상 기준으로 보존하므로 추론 전에 좌우 반전을 하지 않습니다.
실제 장치에서 손의 좌우 라벨과 영상 방향을 검증해야 합니다.
현재 격리된 `.venv`에 시스템 Picamera2를 자동으로 섞지 않았습니다.

## 이번 검증과 이후 검증

다음 검사는 기존 `.venv`에서 수행했고 실제 카메라·모델 추론은 사용하지 않았습니다.

```bash
.venv/bin/python -m pip check
.venv/bin/python -m compileall -q main.py app camera config detection database web tests
MPLCONFIGDIR=/tmp/ai-habit-monitor-matplotlib .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python main.py
```

12개 합성 테스트가 통과했습니다. 좌표·입술 인덱스·빈 결과·알 수 없는 손 라벨,
낮은 가시성·존재 확률, 영상 종횡비·RGB/BGR·배열 형식, 타임스탬프 순서,
지난 좌표 미재사용, 명시적 시작·종료와 실패 시 자원 정리를 확인했습니다.
설치된 API의 옵션 생성까지 확인하되 실제 Landmarker 생성 함수는 mock으로 교체했습니다.
`python -S`의 외부 패키지 없는 import·객체 생성과 다운로드 없는 파일 검사도 확인했습니다.
Flask 상태 API는 서버를 열지 않는 테스트 클라이언트로 확인했습니다.

실제 `.task` 파일은 DNS 오류로 미확보 상태입니다. 모델 검사 명령은 이 상태를
오류 코드 1과 준비 안내로 보고합니다. **실제 모델 로딩·추론·정확도·성능은 검증하지 않았습니다.**
장치 검색, 카메라 열기, 프레임 읽기, 장시간 테스트도 수행하지 않았습니다.

카메라 연결 후에는 별도 허용된 테스트에서 다음을 확인해야 합니다.

1. 공식 파일 확보·해시 검사 후 실제 Tasks 로딩과 종료, native 런타임 호환성.
2. USB/Picamera2 어댑터의 색상·회전·좌우 방향, 촬영 타임스탬프·입력 종료 처리.
3. 앉은 자세에서 어깨·엉덩이·무릎·발목·손목·손끝·입술의 검출 범위와 가림·이탈 시 동작.
4. 손 좌우 분류, 손과 얼굴 가림, 낮은 조명, 거리와 해상도별 검출 안정성.
5. Pose 단독/전체 활성화 시 FPS·추론 지연·CPU·RSS 메모리·온도와 4GB 환경의 장시간 안정성.

## 참고한 공식 자료

- [Pose Tasks](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker?tab=Python)
- [Hand Tasks](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker?tab=Python)
- [Face Tasks](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker?tab=Python)
- [Holistic Tasks](https://developers.google.com/edge/mediapipe/solutions/vision/holistic_landmarker)
- [Pose Raspberry Pi 샘플](https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/pose_landmarker/raspberry_pi)
- [Hand Raspberry Pi 샘플](https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/hand_landmarker/raspberry_pi)

공식 샘플의 카메라·화면 루프나 패키지 설치 스크립트는 실행하지 않았습니다.
현재 Pose 샘플의 Heavy 모델 선택을 그대로 따르지 않고 Lite를 선택했으며,
설치된 Tasks 1.2.3의 Python 소스·옵션 시그니처에 맞춰 구현했습니다.
