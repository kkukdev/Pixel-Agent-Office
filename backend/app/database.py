"""기존 데이터베이스 모듈 경로의 호환 진입점"""

import sys

from app.core import database


# 이전 경로에서 엔진을 교체하는 호출도 동일 모듈에 반영
sys.modules[__name__] = database
