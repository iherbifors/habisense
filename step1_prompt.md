# 1단계 — 라즈베리파이 AI 습관 감지 프로젝트 초기 구축

너는 Raspberry Pi 5 기반 Python AI 프로그램 개발자야.

나는 라즈베리파이 5와 카메라를 이용해서 사용자의 잘못된 습관을 감지하는 프로그램을 개발하려고 해.

## 개발 환경
- 장치: Raspberry Pi 5, RAM 4GB
- 운영체제: Debian GNU/Linux 13 (Trixie)
- 아키텍처: ARM64 (aarch64)
- 개발 방식: Windows VS Code Remote SSH + Codex CLI
- 언어: Python 3
- 프로젝트 위치: ~/projects/ai-habit-monitor

## 최종 개발 목표
1. 다리 떨기 감지 및 횟수 기록
2. 손이 얼굴이나 입으로 접근하는 습관 감지
3. 감지된 행동별 횟수와 지속 시간 기록
4. 잘못된 습관이 발생하면 경고 알림
5. SQLite에 기록 저장
6. Flask 웹페이지에서 일별·주별 통계 확인
7. 카메라를 나중에 연결해도 바로 확장 가능한 구조

## 이번 단계 작업
1. 현재 Python 버전, 운영체제, 사용 가능한 패키지 확인
2. Python 가상환경 생성
3. MediaPipe, OpenCV, Flask, SQLite 등 필요한 기술 선정
4. Raspberry Pi ARM64와 Python 버전 호환성 확인
5. 필요한 Python 라이브러리 설치 및 requirements.txt 작성
6. app, detection, camera, database, web, config 등으로 모듈화된 프로젝트 폴더 구성
7. 설정 파일, 기본 실행 파일, README.md, .gitignore 작성
8. 프로그램의 전체 구조와 구현 순서 문서화

## 참고 자료
- https://developers.google.com/edge/mediapipe/solutions/setup_python
- https://github.com/google-ai-edge/mediapipe-samples

필요하다면 GitHub의 검증된 오픈소스 코드를 참고하되, 라이선스와 현재 라이브러리 버전 호환성을 확인해.

## 중요 조건
- 현재 카메라는 연결하지 않은 상태야.
- 카메라를 열거나 실제 영상을 읽으려 하지 마.
- 실제 영상 테스트 및 성능 측정은 하지 마.
- 필요하다면 Python 구문 검사 정도만 실행해.
- MediaPipe는 최신 Tasks API를 우선 검토해.
- 예전 자료의 ARM64 미지원 정보를 그대로 적용하지 마.
- 시스템 전체 Python 환경에 pip로 강제 설치하지 마.
- SSH, Wi-Fi, 핫스팟, 전원 설정을 변경하지 마.
- 무거운 빌드, OS 재설치, 재부팅은 실행하지 마.
- 기존 파일은 확인 없이 삭제하거나 덮어쓰지 마.

이번에는 1단계만 구현해.

완료 후 생성된 폴더 구조, 설치된 라이브러리, 실행 방법, 발생한 문제와 미검증 항목을 한국어로 요약해 줘.