import argparse
import os

from app.tasks.review_runner import run_next_review_task
from app.tasks.scheduler_settings import SchedulerSettingsError


def main() -> int:
    """
    대기 중인 PR 리뷰를 최대 한 건 처리
    """
    parser = argparse.ArgumentParser(description="대기 중인 PR 리뷰 한 건 실행")
    parser.add_argument("--model", required=True, help="리뷰에 사용할 NVIDIA 모델 ID")
    args = parser.parse_args()

    if not os.getenv("NVIDIA_API_KEY", "").strip():
        parser.error("NVIDIA_API_KEY를 설정해 주세요.")

    try:
        result = run_next_review_task(model=args.model)
    except SchedulerSettingsError as error:
        parser.error(str(error))

    if result is None:
        print("지금 실행할 수 있는 대기 리뷰가 없습니다.")
        return 0

    task_id, status = result
    print(f"{task_id} {status}")
    return 0 if status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
