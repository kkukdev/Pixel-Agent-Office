"""이전 plan_repository 모듈 경로의 호환 진입점"""

import sys

from app.modules.orchestration import plan_repository


# 기존 import와 테스트 패치에서 같은 구현을 참조
sys.modules[__name__] = plan_repository
