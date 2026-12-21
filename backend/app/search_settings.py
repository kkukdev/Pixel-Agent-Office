"""기존 웹 검색 공급자·정책 설정 모듈 경로의 호환 진입점"""

import sys

from app.modules.research import search_settings


# 기존 호출과 테스트 패치에서 동일한 설정 모듈 참조
sys.modules[__name__] = search_settings
