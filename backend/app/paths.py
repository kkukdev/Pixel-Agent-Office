"""기존 프로젝트 경로 모듈의 호환 진입점"""

import sys

from app.core import paths


# 이전 경로에서도 같은 경로 상수 참조
sys.modules[__name__] = paths
