"""저장소 ZIP에서 격리 checkout에 허용되는 일반 파일만 수집"""

import re
from io import BytesIO
from pathlib import Path
from stat import S_IFDIR, S_IFMT, S_IFREG
from unicodedata import normalize
from zipfile import BadZipFile, ZipFile, ZipInfo
from zlib import error as CompressionError


MAX_FILES = 4000
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TREE_BYTES = 48 * 1024 * 1024
_RESERVED = re.compile(r"(?i)(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(?:\..*)?")
_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"\\|?*]')
_PRIVATE = {
    ".git", ".gitmodules", ".gitconfig", ".ssh", ".aws", ".gnupg", ".docker", ".netrc", ".npmrc",
    "secrets", "credentials", "credentials.json", "id_rsa", "id_ed25519",
}


class UnsafeCheckout(ValueError):
    """허용하지 않는 저장소 아카이브 또는 파일 형식"""


def checkout_path_parts(name: str) -> tuple[str, ...]:
    """OS별 별칭과 경로 탈출을 막는 ZIP 멤버 경로 분해"""
    path = tuple(name.removesuffix("/").split("/"))
    if len(name) > 240 or len(path) > 17 or any(
        not part or len(part) > 120 or part.endswith((".", " ")) or _UNSAFE.search(part) or _RESERVED.fullmatch(part)
        for part in path
    ):
        raise UnsafeCheckout("지원하지 않는 checkout 경로입니다.")
    return path


def is_private_checkout_path(path: tuple[str, ...]) -> bool:
    """일반 경로로 섞인 Git 메타데이터와 알려진 인증 파일 제외"""
    return any(
        part in _PRIVATE or part == ".env" or part.startswith(".env.") or part.endswith((".pem", ".key", ".pfx", ".p12"))
        for part in map(str.casefold, path)
    )


def seal_archive(raw: bytes, destination: Path) -> int:
    """단일 루트의 파일을 검증하고 비밀 경로를 제외한 봉인용 ZIP 생성"""
    try:
        with ZipFile(BytesIO(raw)) as source, ZipFile(destination, "x") as sealed:
            entries = sorted(source.infolist(), key=lambda entry: entry.orig_filename)
            if not entries or len(entries) > MAX_FILES:
                raise UnsafeCheckout("checkout 항목 수가 허용 범위를 벗어났습니다.")
            root = checkout_path_parts(entries[0].orig_filename)[0]
            observed: dict[tuple[str, ...], tuple[tuple[str, ...], bool]] = {}
            files: set[tuple[str, ...]] = set()
            total = 0
            count = 0
            for entry in entries:
                prefix, *segments = checkout_path_parts(entry.orig_filename)
                path = tuple(segments)
                directory = entry.is_dir()
                mode = S_IFMT(entry.external_attr >> 16)
                if prefix != root or mode not in (0, S_IFDIR if directory else S_IFREG) or (not path and not directory):
                    raise UnsafeCheckout("checkout 링크 또는 지원하지 않는 ZIP 항목입니다.")
                if directory or is_private_checkout_path(path):
                    continue
                if path in files:
                    raise UnsafeCheckout("중복 checkout 경로입니다.")
                files.add(path)
                # 대소문자·유니코드 정규화와 파일/디렉터리 별칭을 OS와 무관하게 거절
                for size in range(1, len(path) + 1):
                    actual = path[:size]
                    key = tuple(normalize("NFC", part).casefold() for part in actual)
                    kind = (actual, size == len(path))
                    if observed.setdefault(key, kind) != kind:
                        raise UnsafeCheckout("서로 충돌하는 checkout 경로입니다.")
                total += entry.file_size
                if entry.file_size > MAX_FILE_BYTES or total > MAX_TREE_BYTES:
                    raise UnsafeCheckout("checkout 파일 크기 한도를 초과했습니다.")
                with source.open(entry) as stream:
                    content = stream.read(MAX_FILE_BYTES + 1)
                if len(content) != entry.file_size:
                    raise UnsafeCheckout("checkout 파일 크기를 확인할 수 없습니다.")
                # 공급자 ZIP 순서·타임스탬프와 독립적인 파일 스냅샷 유지
                sealed.writestr(ZipInfo("/".join(path)), content)
                count += 1
            if count == 0:
                raise UnsafeCheckout("checkout할 파일이 없습니다.")
            return count
    except (BadZipFile, RuntimeError, NotImplementedError, UnicodeError, EOFError, CompressionError) as error:
        raise UnsafeCheckout("저장소 ZIP 형식을 확인할 수 없습니다.") from error


def unpack_sealed_archive(archive: Path, destination: Path) -> None:
    """검증된 스냅샷의 상대 경로만 새 작업공간으로 복원"""
    with ZipFile(archive) as source:
        for entry in source.infolist():
            path = destination.joinpath(*checkout_path_parts(entry.orig_filename))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(source.read(entry))
