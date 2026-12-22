"""대용량 PR 변경 파일 패치 무결성 검증 및 바이트 한도 기반 리뷰 배치 분할 모듈"""

from collections.abc import Iterator

from app.infrastructure.github.github_pull_requests import PullRequestFile, PullRequestFiles


MAX_BATCH_BYTES = 48 * 1024
MAX_BATCHES = 50


class ReviewBatchError(ValueError):
    """PR 패치 누락·잘림 또는 리뷰 배치 한도 초과 시 발생하는 예외"""

    def __init__(self, code: str, message: str) -> None:
        """배치 분할 오류 코드와 안내 메시지 초기화"""
        super().__init__(message)
        self.code = code


def _file_parts(file: PullRequestFile) -> Iterator[str]:
    """단일 파일 패치의 줄 수 정합성 검증 및 바이트 한도 이내 청크 분할 산출"""
    path = file.filename
    if file.previous_filename:
        path = f"{file.previous_filename} → {path}"

    heading = f"파일: {path}\n변경 유형: {file.status}\n"

    if not file.patch:
        if file.status == "renamed" and file.additions == file.deletions == 0:
            yield f"{heading}텍스트 변경 없이 경로가 바뀌었습니다."
            return
        raise ReviewBatchError("review_patch_incomplete", f"패치를 확인할 수 없습니다: {path}")

    # GitHub API 응답에서 패치가 생략·절단됐는지 additions/deletions 줄 수로 검증
    lines = file.patch.split("\n")
    if (
        not lines[0].startswith("@@ ")
        or sum(line.startswith("+") for line in lines) != file.additions
        or sum(line.startswith("-") for line in lines) != file.deletions
    ):
        raise ReviewBatchError("review_patch_incomplete", f"패치 줄 수가 일치하지 않습니다: {path}")

    parts = [heading]
    size = len(heading.encode("utf-8"))
    hunk = ""

    for line in lines:
        if line.startswith("@@ "):
            hunk = line

        part = f"{line}\n"
        part_size = len(part.encode("utf-8"))

        # 현재 파일 청크가 배치 바이트 상한을 넘으면 원본 hunk 헤더를 붙여 다음 청크로 분할
        if size + part_size > MAX_BATCH_BYTES and len(parts) > 1:
            yield "".join(parts)
            prefix = f"{heading}원본 변경 블록: {hunk}\n"
            parts = [prefix]
            size = len(prefix.encode("utf-8"))

        if size + part_size > MAX_BATCH_BYTES:
            raise ReviewBatchError("review_input_too_large", f"패치 한 줄이 너무 큽니다: {path}")

        parts.append(part)
        size += part_size

    yield "".join(parts)


def build_review_batches(pull_request: PullRequestFiles) -> list[str]:
    """PR 변경 파일 패치 전체 검증 및 크기·개수 제한 이내 리뷰 묶음 목록 생성"""
    batches: list[str] = []
    current: list[str] = []
    size = 0

    for file in pull_request.files:
        for part in _file_parts(file):
            part_size = len(part.encode("utf-8"))
            if current and size + 2 + part_size > MAX_BATCH_BYTES:
                batches.append("\n\n".join(current))
                current = []
                size = 0

            size += part_size + (2 if current else 0)
            current.append(part)

    if current:
        batches.append("\n\n".join(current))

    if len(batches) > MAX_BATCHES:
        raise ReviewBatchError("review_input_too_large", "리뷰 묶음 수가 한도를 초과했습니다.")

    return batches