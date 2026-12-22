"""기존 작업 요청·응답 스키마 모듈 경로의 호환 진입점"""

import sys

from app.modules.tasks import task_schemas


# 기존 호출과 테스트 패치에서 동일한 작업 모듈 참조
sys.modules[__name__] = task_schemas
