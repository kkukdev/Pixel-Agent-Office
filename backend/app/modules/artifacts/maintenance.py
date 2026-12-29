"""통합 워커 및 운영자 CLI에서 실행하는 만료 산출물 정리"""

import argparse
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from app.core.operational_log import log_event
from app.modules.artifacts.artifact_store import purge_expired


SWEEP_INTERVAL_SECONDS = 300


class ArtifactMaintenance:
    """통합 워커 폴링에서 정리 실행 간격을 제한"""

    def __init__(self) -> None:
        """첫 폴링에서 정리 예약"""
        self._next_sweep = 0.0

    def sweep_if_due(self) -> None:
        """정리가 일시적으로 실패해도 작업 점유는 유지하고 다음 순회에서 재시도"""
        now = monotonic()
        if now < self._next_sweep:
            return
        self._next_sweep = now + SWEEP_INTERVAL_SECONDS
        try:
            result = purge_expired()
            if result.failed:
                log_event("artifact_cleanup_failed", service="artifacts", error_code="file_cleanup_failed")
        except (OSError, SQLAlchemyError) as error:
            log_event("artifact_cleanup_failed", service="artifacts", error_type=type(error).__name__)


def main() -> int:
    """운영자가 명시적으로 요청한 만료 파일만 정리하고 건수 반환"""
    parser = argparse.ArgumentParser(description="Workspace 만료 산출물 및 고아 파일 정리")
    parser.add_argument("--purge-expired", action="store_true", help="만료 파일과 중단된 발행 파일 정리")
    args = parser.parse_args()
    if not args.purge_expired:
        parser.error("--purge-expired를 지정해 주세요.")
    try:
        result = purge_expired()
    except (OSError, SQLAlchemyError):
        parser.error("산출물 저장소와 DB 연결을 확인해 주세요.")
    print(f"expired={result.expired} orphaned={result.orphaned} failed={result.failed}")
    return int(result.failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
