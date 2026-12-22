"""기존 오피스 상태 조회와 작업 SSE 모듈 경로의 호환 진입점"""

import sys

from app.modules.office import office_router


# 기존 호출과 테스트 패치에서 동일한 모듈 참조
sys.modules[__name__] = office_router
