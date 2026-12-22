"""백엔드 패키지 및 프로젝트 루트 디렉토리 기준 경로 상수 모듈"""

from pathlib import Path


# core/ 모듈 위치를 기준으로 backend/ 디렉토리 계산
BACKEND_DIR = Path(__file__).resolve().parents[2]
# 저장소 최상위 루트 디렉토리 경로
PROJECT_ROOT = BACKEND_DIR.parent
