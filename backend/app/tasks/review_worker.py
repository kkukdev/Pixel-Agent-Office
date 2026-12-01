import argparse
import os
import signal
import sys
from time import sleep
from types import FrameType

from app.agent_settings import AgentSettingsError
from app.tasks.review_runner import run_next_review_task
from app.tasks.scheduler_settings import SchedulerSettingsError
from app.tasks.task_repository import ReviewLeaseLostError


POLL_INTERVAL_SECONDS = 2


def _watch_reviews(model: str) -> int:
    """대기 리뷰를 차례로 처리하고 현재 리뷰를 마친 뒤 종료한다."""
    stop_requested = False

    def request_stop(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    previous_sigint = signal.signal(signal.SIGINT, request_stop)
    previous_sigterm = signal.signal(signal.SIGTERM, request_stop)
    try:
        print("PR 리뷰 워커를 시작했습니다. Ctrl+C로 종료할 수 있습니다.", flush=True)
        while not stop_requested:
            try:
                result = run_next_review_task(model=model)
            except ReviewLeaseLostError as error:
                print(str(error), file=sys.stderr, flush=True)
                continue

            if result is None:
                if not stop_requested:
                    sleep(POLL_INTERVAL_SECONDS)
                continue

            task_id, status = result
            print(f"{task_id} {status}", flush=True)
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)

    print("PR 리뷰 워커를 종료했습니다.", flush=True)
    return 0


def main() -> int:
    """
    대기 중인 PR 리뷰를 한 번 또는 계속 처리
    """
    parser = argparse.ArgumentParser(description="대기 중인 PR 리뷰 실행")
    parser.add_argument("--model", required=True, help="리뷰에 사용할 NVIDIA 모델 ID")
    parser.add_argument("--watch", action="store_true", help="종료 요청까지 대기열을 계속 확인")
    args = parser.parse_args()

    if not os.getenv("NVIDIA_API_KEY", "").strip():
        parser.error("NVIDIA_API_KEY를 설정해 주세요.")

    try:
        if args.watch:
            return _watch_reviews(args.model)
        result = run_next_review_task(model=args.model)
    except (AgentSettingsError, SchedulerSettingsError) as error:
        parser.error(str(error))

    if result is None:
        print("지금 실행할 수 있는 대기 리뷰가 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 0 if status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
