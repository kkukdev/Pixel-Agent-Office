"""기존 통합 워커의 import 및 CLI 호환 진입점"""

import sys

from app.workers import unified_worker


if __name__ == "__main__":
    raise SystemExit(unified_worker.main())
else:
    # 기존 import와 테스트 패치에서 같은 구현을 참조
    sys.modules[__name__] = unified_worker
