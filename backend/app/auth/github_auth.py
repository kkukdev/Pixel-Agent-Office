"""기존 GitHub OAuth·세션 인증 모듈 경로의 호환 진입점"""

import sys

from app.modules.auth import github_auth


# 기존 호출과 테스트 패치에서 동일한 인증 모듈 참조
sys.modules[__name__] = github_auth
