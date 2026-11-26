# 추적 모델 관리

`manifest.json`에 모델별 공식 URL, 버전, 예상 파일 크기, SHA-256, 라이선스와 출처를 기록합니다.
YuNet은 OpenCV Zoo의 커밋을 고정하고 MediaPipe는 Google Storage의 `float16/1` 버전을 사용합니다.

| 작업 | 파일 | 파일 크기 | 모델 카드·라이선스 근거 |
| --- | --- | --- | --- |
| Pose Lite / BlazePose GHUM | `pose_landmarker_lite.task` | 5,777,746 bytes | [공식 문서 연결 모델 카드](https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite) |
| Hand Full | `hand_landmarker.task` | 7,819,105 bytes | [공식 문서 연결 모델 카드](https://huggingface.co/litert-community/MediaPipe-HandLandmarker-Full) |
| YuNet (기본 얼굴) | `face_detection_yunet_2026may.onnx` | 229,738 bytes | [OpenCV Zoo 모델](https://github.com/opencv/opencv_zoo/tree/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet) · [MIT 라이선스](https://github.com/opencv/opencv_zoo/blob/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet/LICENSE) |
| Face / FaceMesh V2 (비교·복구) | `face_landmarker.task` | 3,758,596 bytes | [공식 문서 연결 모델 카드](https://huggingface.co/litert-community/MediaPipe-FaceLandmarker) |

YuNet `2026may`는 OpenCV 5.x에서 가변 입력 크기를 지원하는 공식 모델입니다.
공식 Git LFS 포인터에 명시된 SHA-256은
`ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0`입니다.
수동 준비 시에는 실제 ONNX 파일을 저장하세요. Git LFS 포인터 텍스트는 크기 검사에서 거부됩니다.
[ONNX 원본 다운로드](https://media.githubusercontent.com/media/opencv/opencv_zoo/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet/face_detection_yunet_2026may.onnx) · [공식 Git LFS 포인터](https://raw.githubusercontent.com/opencv/opencv_zoo/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet/face_detection_yunet_2026may.onnx)

2026-11-24에 Google의 각 Tasks 문서가 연결하는 모델 카드에서 Apache-2.0,
해시, Google Storage 버전 `1`의 원본과 동일하다는 출처 기록을 확인했습니다.
각 카드가 연결하는 Google 모델 카드 PDF의 라이선스 안내를 근거로 제시합니다.
문서 웹페이지의 CC-BY 라이선스나 샘플 코드 라이선스를 모델 라이선스로 대신하지 않습니다.
Apache-2.0 전문은 `LICENSE-APACHE-2.0.txt`에 보관했습니다
(설치된 MediaPipe 배포판에 포함된 동일한 표준 라이선스 전문).
YuNet 모델의 MIT 라이선스 전문은 `LICENSE-YUNET.txt`에 있습니다.
원본 파일을 변경하지 않으며, 재배포 시 출처·라이선스와 원본에 포함된 고지를 유지해야 합니다.

네트워크가 가능한 일반 터미널에서 프로젝트 루트를 기준으로 실행합니다.
이 명령은 라이브러리 설치, 카메라 실행, AI 추론을 하지 않습니다.

```bash
# 기본 구성 (Pose Lite, Hand, YuNet) 다운로드 및 무결성 검사
.venv/bin/python -m detection.model_assets --download

# 네트워크 없이 기본 구성 검사
.venv/bin/python -m detection.model_assets

# 기존 Pose·Hand를 유지하고 YuNet만 준비
.venv/bin/python -m detection.model_assets --download --tasks yunet

# 비교·복구용 Face Landmarker만 준비 또는 검사
.venv/bin/python -m detection.model_assets --download --tasks face
.venv/bin/python -m detection.model_assets --tasks face
```

이미 정상인 파일은 다시 다운로드하지 않습니다. 크기·해시가 다른 기존 파일은
덮어쓰지 않고 오류로 보고합니다. 실패한 다운로드의 임시 `.part` 파일은 정리합니다.
수동으로 같은 공식 파일을 받아 이 디렉터리에 넣어도 검사 명령을 사용할 수 있습니다.
런타임 추적기는 자동 다운로드 없이 로컬 파일 검증 후에만 모델을 로딩합니다.

`.task`와 `.onnx`는 `.gitignore`로 제외하고, 이 문서·manifest·라이선스 정보는 관리 대상에 포함합니다.
