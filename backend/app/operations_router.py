"""기존 작업 큐와 실행 임대 상태 조회 모듈 경로의 호환 진입점"""

import sys

from app.modules.operations import operations_router


# 기존 호출과 테스트 패치에서 동일한 모듈 참조
sys.modules[__name__] = operations_router
