"""이전 permission_repository 모듈 경로의 호환 진입점"""

import sys

from app.modules.permissions import permission_repository


# 기존 import와 테스트 패치에서 같은 구현을 참조
sys.modules[__name__] = permission_repository
