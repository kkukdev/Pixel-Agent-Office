"""이전 web_search_pipeline 모듈 경로의 호환 진입점"""

import sys

from app.modules.research import web_search_pipeline


# 기존 import와 테스트 패치에서 같은 구현을 참조
sys.modules[__name__] = web_search_pipeline
