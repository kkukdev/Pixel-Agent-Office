"""기존 웹 검색 모듈 경로의 호환 진입점"""

import sys

from app.infrastructure.search import web_search


# 기존 import와 테스트 패치에서 동일한 검색 어댑터 모듈 참조
sys.modules[__name__] = web_search
