from collections.abc import Iterator

from app.integrations.github_pull_requests import PullRequestFile, PullRequestFiles


MAX_BATCH_BYTES = 48 * 1024
MAX_BATCHES = 50


class ReviewBatchError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _file_parts(file: PullRequestFile) -> Iterator[str]:
    path = file.filename
    if file.previous_filename:
        path = f"{file.previous_filename} → {path}"

    heading = f"파일: {path}\n변경 유형: {file.status}\n"

    if not file.patch:
        if file.status == "renamed" and file.additions == file.deletions == 0:
            yield f"{heading}텍스트 변경 없이 경로가 바뀌었습니다."
            return
        raise ReviewBatchError("review_patch_incomplete", f"패치를 확인할 수 없습니다: {path}")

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
    """
    파일별 변경을 빠짐없이 확인한 뒤 크기 제한 안에서 묶음으로 나누어 반환
    """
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