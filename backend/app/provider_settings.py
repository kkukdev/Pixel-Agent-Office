"""기존 역할별 공급자·모델 설정 모듈 경로의 호환 진입점"""

import sys

from app.modules.providers import provider_settings


# 기존 호출과 테스트 패치에서 동일한 설정 모듈 참조
sys.modules[__name__] = provider_settings
