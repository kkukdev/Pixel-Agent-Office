"""기존 역할 명령 저장소 모듈 경로의 호환 진입점"""

import sys

from app.modules.tasks import command_repository


# 기존 호출과 테스트 패치에서 동일한 작업 모듈 참조
sys.modules[__name__] = command_repository
