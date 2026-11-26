# 2단계 — MediaPipe AI 신체 관절 추적 모듈 개발

앞서 구현한 ai-habit-monitor 프로젝트를 이어서 개발해 줘.

1단계에서 작성한 파일과 환경을 먼저 확인하고 기존 구조를 유지해.

## 이번 단계 목표
카메라 영상에서 손, 얼굴, 다리의 관절 좌표를 추출하는 AI 모듈을 구현한다.

## 기능 1. 신체 자세 추적
MediaPipe Pose Landmarker를 이용해 다음 위치를 추적할 수 있게 구현해.
- 좌우 엉덩이
- 좌우 무릎
- 좌우 발목
- 어깨 및 상체
- 좌우 손목

각 관절의 x, y, z 좌표와 신뢰도 또는 가시성 정보를 내부 데이터 구조로 변환해.

## 기능 2. 손 및 얼굴 추적
MediaPipe Hand Landmarker, Face Landmarker 또는 Holistic Landmarker를 활용해.
- 좌우 손 위치
- 손끝 및 주요 손가락 관절
- 얼굴 위치
- 입 주변 위치
- 손과 얼굴 사이의 거리 계산에 필요한 좌표

## 기능 3. 추적 처리 모듈
- 프레임마다 관절 좌표를 반환하는 인터페이스 작성
- 카메라 입력과 AI 추론 코드를 분리
- 관절이 감지되지 않을 때 안전하게 처리
- 추론 결과에 타임스탬프 포함
- 프레임 간 관절 좌표를 처리할 수 있도록 설계
- 추후 USB 웹캠이나 Raspberry Pi 카메라를 선택할 수 있는 구조 작성

## 성능 고려
Raspberry Pi 5의 RAM은 4GB이므로 가벼운 모델과 낮은 해상도를 우선 고려해.

Holistic과 개별 Landmarker를 비교하여 안정성과 예상 리소스 사용량을 고려해 선택하고 이유를 설명해.

모델 다운로드가 필요하다면 공식 출처와 라이선스를 확인하고 프로젝트 내부에서 관리해.

## 참고 GitHub
- https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/pose_landmarker/raspberry_pi
- https://github.com/google-ai-edge/mediapipe-samples/tree/main/examples/hand_landmarker/raspberry_pi

참고 코드가 현재 MediaPipe 버전과 다르면 최신 공식 API에 맞게 수정해.

## 제한 조건
- 현재 카메라는 연결하지 않았어.
- 실제 카메라 실행은 하지 마.
- 모델 성능이나 정확도를 검증했다고 주장하지 마.
- 카메라 없이 모듈을 import할 수 있도록 구성해.
- 필요할 경우 가상의 관절 좌표로 간단한 함수 확인만 진행해.
- 무거운 모델 반복 실행과 장시간 테스트는 하지 마.
- 1단계에서 만든 기존 코드를 불필요하게 변경하지 마.

이번에는 신체 관절 추적 모듈까지만 구현하고, 다음 단계에서 습관 판단 알고리즘을 연결할 수 있도록 준비해.

완료 후 추적 가능한 관절 목록, 사용 모델, 코드 위치, 카메라 연결 후 필요한 검증 사항을 요약해 줘.