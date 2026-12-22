"""이전 worker_loop 모듈 경로의 호환 진입점"""

import sys

from app.workers import worker_loop


# 기존 import와 테스트 패치에서 같은 구현을 참조
sys.modules[__name__] = worker_loop
