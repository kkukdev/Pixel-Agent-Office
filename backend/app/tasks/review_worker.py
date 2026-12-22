"""기존 PR 리뷰 워커의 import 및 CLI 호환 진입점"""

import sys

from app.workers import review_worker


if __name__ == "__main__":
    raise SystemExit(review_worker.main())
else:
    # 기존 import와 테스트 패치에서 같은 구현을 참조
    sys.modules[__name__] = review_worker
