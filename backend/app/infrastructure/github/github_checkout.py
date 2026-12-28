"""고정 커밋의 GitHub 아카이브를 단일 저장소 읽기 권한으로 수집"""

import re
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlsplit

import httpx2

from app.infrastructure.github.github_client import _github_client, issue_repository_access
from app.modules.projects.repository_settings import AllowedRepository


MAX_DOWNLOAD_BYTES = 16 * 1024 * 1024


class CheckoutSourceError(RuntimeError):
    """인증정보·응답 본문을 제외한 저장소 수집 실패"""


def _download_target(location: str, repository_path: str, base_sha: str) -> str:
    """공식 HTTPS 리디렉션을 검증하고 고정 호스트로 보낼 요청 경로만 반환"""
    url = urlsplit(location)
    expected = repository_path.removeprefix("/repos")
    paths = {f"{expected}/{kind}/{base_sha}".casefold() for kind in ("legacy.zip", "zip")}
    if url.scheme != "https" or url.netloc != "codeload.github.com" or url.fragment or url.path.casefold() not in paths:
        raise CheckoutSourceError("공식 저장소 아카이브 주소를 확인할 수 없습니다.")
    return f"{url.path}?{url.query}" if url.query else url.path


def fetch_checkout(repository: AllowedRepository, base_sha: str) -> bytes:
    """명시적으로 허용한 저장소의 고정 SHA만 제한된 크기로 다운로드"""
    if not repository.workspace_checkout or re.fullmatch(r"[0-9a-f]{40}", base_sha) is None:
        raise CheckoutSourceError("승인된 저장소의 고정 커밋이 필요합니다.")
    try:
        with _github_client() as client:
            path, headers = issue_repository_access(client, repository, {"contents": "read"}, exact=True)
            with client.stream("GET", f"{path}/zipball/{base_sha}", headers=headers, follow_redirects=False) as reply:
                if reply.status_code != 302:
                    raise CheckoutSourceError("고정 커밋의 아카이브를 찾을 수 없습니다.")
                target = _download_target(reply.headers["Location"], path, base_sha)

        # 별도 HTTPS 연결에서 설치 토큰 전달·자동 리디렉션·서명된 URL 로깅 방지
        deadline = monotonic() + 30
        content = bytearray()
        with closing(HTTPSConnection("codeload.github.com", timeout=10)) as download:
            download.request("GET", target, headers={"Accept-Encoding": "identity"})
            with closing(download.getresponse()) as archive:
                if archive.status != 200 or archive.getheader("Content-Encoding", "identity") != "identity":
                    raise CheckoutSourceError("공식 아카이브 다운로드를 확인할 수 없습니다.")
                while chunk := archive.read1(64 * 1024):
                    if len(content) + len(chunk) > MAX_DOWNLOAD_BYTES or monotonic() >= deadline:
                        raise CheckoutSourceError("저장소 다운로드 크기 또는 시간 한도를 초과했습니다.")
                    content.extend(chunk)
        return bytes(content)
    except (httpx2.HTTPError, HTTPException, KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
        if isinstance(error, CheckoutSourceError):
            raise
        raise CheckoutSourceError("저장소의 읽기 권한 또는 고정 커밋 다운로드를 확인할 수 없습니다.") from None
