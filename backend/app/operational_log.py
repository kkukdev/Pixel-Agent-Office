"""기존 운영 로그 모듈 경로의 호환 진입점"""

import sys

from app.core import operational_log


# 기존 로거와 작업 컨텍스트의 모듈 인스턴스 공유
sys.modules[__name__] = operational_log
