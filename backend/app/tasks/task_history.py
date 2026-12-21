"""기존 작업 상태 이력 모듈 경로의 호환 진입점"""

import sys

from app.modules.tasks import task_history


# 기존 호출과 테스트 패치에서 동일한 작업 모듈 참조
sys.modules[__name__] = task_history
