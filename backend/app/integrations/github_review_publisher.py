"""기존 GitHub 연동 모듈 경로의 호환 진입점"""

import sys

from app.infrastructure.github import github_review_publisher


# 이전 경로의 import와 패치도 동일한 모듈 인스턴스에 연결
sys.modules[__name__] = github_review_publisher
