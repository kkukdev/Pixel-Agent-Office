"""기존 허용 저장소 설정 모듈 경로의 호환 진입점"""

import sys

from app.modules.projects import repository_settings


# 기존 호출과 테스트 패치에서 동일한 프로젝트 모듈 참조
sys.modules[__name__] = repository_settings
