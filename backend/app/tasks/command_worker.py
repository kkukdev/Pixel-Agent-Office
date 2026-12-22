"""기존 역할 명령 워커의 import 및 CLI 호환 진입점"""

import sys

from app.workers import command_worker


if __name__ == "__main__":
    raise SystemExit(command_worker.main())
else:
    # 기존 import와 테스트 패치에서 같은 구현을 참조
    sys.modules[__name__] = command_worker
