"""이전 공급자 연동 모듈 경로의 호환 진입점"""

import sys

from app.infrastructure.llm import chat_completions


# 이전 import에서도 새 구현의 모듈 인스턴스 공유
sys.modules[__name__] = chat_completions
