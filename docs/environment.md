# 환경·호환성·설치 기록

확인일: 2026-11-24 (Asia/Seoul).

## 2단계 최신 상태

사용자가 일반 터미널에서 1단계의 설치 실패를 해결했습니다. 이번 작업은 기존
`.venv`를 그대로 사용했으며 패키지 설치·업그레이드·venv 재생성을 하지 않았습니다.

- 실제 설치: MediaPipe 1.2.3, opencv-contrib-python 5.1.0.95,
  NumPy 2.5.5, Flask 3.1.3. 이 패키지들의 import 및 native 공유 라이브러리 로딩 확인.
- `.venv/bin/python -m pip check`: `No broken requirements found.`
- 실제 전이 의존성 목록은 프로젝트 루트 `requirements.lock.txt`에 기록.
- Tasks Pose/Hand/Face 옵션과 `detect_for_video` 시그니처 확인. Holistic Tasks API도 존재함.
- 합성 데이터·mock 테스트 12개, 구문 검사, 기본 상태 CLI, Flask 테스트 클라이언트 응답 확인.
- 추적기 모듈은 `python -S`에서도 import·생성 가능하며 외부 AI 패키지를 자동으로 로딩하지 않음.
- 모델은 공식 출처·버전·SHA-256·Apache-2.0을 [모델 관리 문서](../models/README.md)에 기록.
- 공식 모델 서버 연결은 현재 작업 셸의 DNS 오류로 실패. 실제 `.task` 파일 미확보,
  모델 로딩·실제 추론·정확도·성능은 미검증. 카메라 검색·열기·영상 읽기도 미수행.

MediaPipe import 시 쓰기 불가한 기본 Matplotlib 설정 경로의 임시 캐시 안내가 있었고,
테스트 명령에서는 `MPLCONFIGDIR=/tmp/ai-habit-monitor-matplotlib`만 지정했습니다.
시스템 설정이나 venv는 변경하지 않았습니다. Picamera2 통합도 후속 작업입니다.

**아래 내용은 1단계 당시 환경과 설치 실패의 보존 기록입니다.**
아래의 '설치 대기'·'pip만 존재'·'import 미검증'은 당시 상태이며 현재 상태는 위 내용입니다.
현재 추적 모듈과 검증 범위는 [2단계 설명](tracking.md)을 참고하세요.

## 직접 확인한 환경

| 항목 | 결과 |
| --- | --- |
| Python | /usr/bin/python3, CPython 3.13.5 |
| OS | Debian GNU/Linux 13 (Trixie), VERSION 13.7 |
| 아키텍처 | aarch64 |
| glibc | 2.41 |
| 메모리 | 약 4.0 GiB |
| 저장공간 | 작업 시작 시 약 46 GiB 여유 |
| 시스템 pip | 25.1.1 |
| SQLite | Python sqlite3 기본 제공, SQLite 3.46.1 |
| venv / ensurepip | 기본 제공, 가상환경 생성 성공 |
| .venv | Python 3.13.5, pip 25.1.1, 시스템 패키지 상속 안 함 |

시스템 패키지는 `python3 -m pip list` 및 `importlib.util.find_spec`로 확인했습니다.
관련 패키지로 NumPy 2.2.4, Picamera2 0.3.37, PyYAML 6.0.2가 있었으며
MediaPipe·cv2·Flask는 없었습니다. Picamera2를 import하거나 카메라를 조회하지 않았습니다.
시스템 NumPy·Picamera2는 격리된 `.venv`에서 자동으로 사용할 수 없습니다.
CSI 카메라를 선택하는 후속 단계에서 배포판 libcamera와 Picamera2의 연결 방식을
별도로 검토해야 합니다. 이번에는 `--system-site-packages`를 사용하지 않았습니다.

## 공식 자료 기반 호환성 판단

1. [MediaPipe Python 설정 안내](https://developers.google.com/edge/mediapipe/solutions/setup_python)는
   Raspberry Pi 5 이상, ARM64 Linux, glibc 2.28 이상 및 Python 3.9~3.14를 명시합니다.
2. [MediaPipe 1.2.3 배포 파일](https://pypi.org/project/mediapipe/1.2.3/)에서
   `mediapipe-1.2.3-py3-none-manylinux_2_28_aarch64.whl`을 확인했습니다.
   현재 Python·아키텍처·glibc는 해당 태그 조건에 부합합니다.
3. [MediaPipe 1.2.3 의존성 메타데이터](https://pypi.org/pypi/mediapipe/1.2.3/json)는
   absl-py, certifi, NumPy, sounddevice, flatbuffers, opencv-contrib-python,
   matplotlib를 요구합니다. 이 항목들은 **예상 전이 의존성**이며 설치된 목록이 아닙니다.
4. [OpenCV 배포 안내](https://pypi.org/project/opencv-contrib-python/5.1.0.95/)는
   하나의 `cv2` 배포판만 설치하도록 안내하며, CPython abi3 ARM64 Linux wheel을 제공합니다.
   `cp37-abi3`는 Python 3.7만을 의미하지 않으며 CPython 3.13에서도 태그상 사용 가능합니다.
   MediaPipe의 배포 의존성을 유지하기 위해 headless 변형과 중복 설치하지 않습니다.
5. [Flask 3.1.3](https://pypi.org/project/Flask/3.1.3/)는 Python 3.9 이상을 요구하며
   아키텍처 독립 wheel을 제공합니다.

이 판단은 **공식 문서·배포 메타데이터 기준**입니다. 전체 의존성 해석, wheel 다운로드,
설치 후 native 라이브러리 로딩과 Tasks 실행까지 확인했다는 의미는 아닙니다.
오래된 ARM64 미지원 설명 때문에 Python을 내리거나 소스 빌드를 시도하지 않았습니다.
OpenCV의 GUI 관련 공유 라이브러리와 MediaPipe 전이 의존성의 native 라이브러리는
설치 후 import 단계에서 확인해야 합니다. OS 패키지는 추가 설치하지 않았습니다.

## 설치 실패 기록

실행한 최종 설치 명령:

```bash
.venv/bin/python -m pip install --no-cache-dir --timeout 15 --retries 1 -r requirements.txt
```

초기 wheel 해석 확인에서도 DNS 연결 오류가 발생했습니다.
오류는 `Failed to establish a new connection: [Errno -2] Name or service not known`입니다.
pip가 사용하는 인덱스는 시스템 설정상 `https://pypi.org/simple`과
`https://www.piwheels.org/simple`입니다. 인덱스 설정은 변경하지 않았습니다.
마지막 `No matching distribution found`는 네트워크 오류 이후 결과이므로
현재 장치에 호환 wheel이 없다는 근거로 사용하지 않았습니다.

이 작업의 셸 네트워크 접근이 제한되어 설치를 완료하지 못했습니다.
기본 캐시 경로도 쓰기 불가 경고가 있어 설치 시 `--no-cache-dir`를 사용했습니다.
읽기 가능한 캐시에서 필요한 wheel을 찾지 못했습니다.
시스템 Python에 pip 설치, 강제 설치 옵션, 무거운 빌드, OS 수정은 사용하지 않았습니다.

실제 `.venv` 설치 목록: **pip 25.1.1만 존재**.
MediaPipe, OpenCV, Flask, NumPy와 전이 의존성은 설치 대기 상태입니다.
SQLite와 TOML 등의 표준 라이브러리는 pip로 설치하지 않습니다.
requirements는 선정 목록이며 검증 완료된 lock 파일은 아닙니다.

## 라이선스와 참고 코드

| 대상 | 라이선스 / 이용 방식 |
| --- | --- |
| MediaPipe | Apache-2.0, 공식 API를 후속 단계에서 사용 예정 |
| OpenCV Python 배포 | 배포 스크립트 MIT, OpenCV Apache-2.0, wheel 내 제3자 고지 확인 필요 |
| Flask | BSD-3-Clause |
| NumPy | BSD-3-Clause 및 배포 바이너리 내 제3자 고지 |
| SQLite | Public Domain, Python sqlite3 바인딩은 Python 라이선스 적용 |
| mediapipe-samples | Apache-2.0, 구조 참고만 수행; 코드 복사 없음 |

사용자 제공 [공식 샘플 저장소](https://github.com/google-ai-edge/mediapipe-samples)와
[라이선스](https://github.com/google-ai-edge/mediapipe-samples/blob/main/LICENSE)를 확인했습니다.
모델은 다운로드하지 않았습니다. 향후 모델·전이 의존성·바이너리를 재배포할 경우
각 라이선스와 고지 파일도 함께 확인합니다.

## 검증 및 미검증 항목

- 완료: 환경·기존 패키지 확인, 격리 venv 생성, 공식 문서·wheel 태그 검토,
  프로젝트 Python 파일의 `compileall` 구문 검사.
- 설치 대기: 전체 Python 의존성 다운로드·해석·설치, `pip check`, 버전 lock 작성.
- 미검증: MediaPipe Tasks 및 cv2/Flask import, native 공유 라이브러리 로딩,
  SQLite 스키마 실제 생성, Flask HTTP 응답, 설정 오류 분기의 실행 동작.
- 미수행: 카메라 열기·장치 검색·프레임 읽기·영상 테스트·모델 추론·성능 측정.
- 보존: 기존 단계별 프롬프트 파일. SSH·Wi-Fi·핫스팟·전원 설정을 수정하지 않았으며
  OS 재설치와 재부팅도 수행하지 않았습니다.
