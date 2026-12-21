"""기존 에이전트 역할·좌석 설정 모듈 경로의 호환 진입점"""

import sys

from app.modules.agents import agent_settings


# 기존 호출과 테스트 패치에서 동일한 모듈 참조
sys.modules[__name__] = agent_settings
