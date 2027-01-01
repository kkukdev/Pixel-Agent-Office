"""컨테이너 내부에서만 접근 가능한 정적 Preview와 빌드·health 증거 제공"""

import json
import os
from functools import partial
from http.client import HTTPConnection, HTTPException
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from socket import socket
from sys import stdout
from time import sleep, time
from zipfile import BadZipFile

from build_static import OUTPUT_BYTES, BuildError, prepared_build
from preview_isolation import IsolationError


SCRATCH = Path("/scratch")
RESULT = SCRATCH / "build-result.json"
PORT = 8080
TTL_SECONDS = 900
BUILD_EXIT_CODES = {"isolation": 20, "input": 21, "vite": 22, "build_timeout": 23, "output": 24}


class StaticPreview(SimpleHTTPRequestHandler):
    """검증된 산출물 디렉터리만 제공하고 요청 원문과 디렉터리 목록 제외"""

    def list_directory(self, path: str) -> None:
        """정적 인덱스가 없는 경로의 파일 목록 노출 차단"""
        self.send_error(404)

    def log_message(self, format: str, *args: object) -> None:
        """파일 경로나 요청 헤더를 컨테이너 로그에 쓰지 않음"""


class PreviewHttpServer(HTTPServer):
    """내부 HTTP 연결이 Preview 종료를 장기간 막지 않도록 제한"""

    def get_request(self) -> tuple[socket, tuple[str, int]]:
        """요청을 보내지 않는 내부 클라이언트에도 연결 시간 제한 적용"""
        connection, address = super().get_request()
        connection.settimeout(2)
        return connection, address


def probe() -> dict:
    """빌드 결과 파일과 내부 HTTP 응답을 독립적으로 확인"""
    if not RESULT.is_file():
        return {"built": None, "healthy": False}
    built = json.loads(RESULT.read_text(encoding="utf-8"))
    client = HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        client.request("HEAD", "/")
        return {"built": built, "healthy": client.getresponse().status == 200}
    except (OSError, HTTPException):
        return {"built": built, "healthy": False}
    finally:
        client.close()


def relay_asset(method: str, path: str, task_id: str, snapshot: str, image: str, output: str) -> int:
    """호스트가 승인한 산출물에서 GET·HEAD 응답만 고정 루프백으로 조회"""
    built = json.loads(RESULT.read_text(encoding="utf-8"))
    if (method not in ("GET", "HEAD") or
        tuple(built[key] for key in ("task_id", "content_sha256", "builder_image_id", "output_sha256"))
        != (task_id, snapshot, image, output)):
        return 1
    client = HTTPConnection("127.0.0.1", PORT, timeout=3)
    try:
        client.request(method, path)
        response = client.getresponse()
        if response.status != 200:
            stdout.buffer.write(b"null\n")
            return 0
        length = int(response.getheader("Content-Length", "-1"))
        if not 0 <= length <= OUTPUT_BYTES:
            return 1
        body = response.read(length + 1) if method == "GET" else b""
        if method == "GET" and len(body) != length:
            return 1
        headers = {"length": length, "type": response.getheader("Content-Type", "application/octet-stream")}
        stdout.buffer.write(json.dumps(headers).encode("ascii") + b"\n" + body)
        return 0
    finally:
        client.close()


def main() -> int:
    """고정 스냅샷을 빌드하고 승인된 실행 TTL까지 별도 네트워크 없이 제공"""
    try:
        expires = int(os.environ["PREVIEW_RUN_EXPIRES_AT"])
        if not 0 < expires - time() <= TTL_SECONDS:
            return BUILD_EXIT_CODES["input"]
        with prepared_build(Path("/approval.json"), Path("/input"), SCRATCH, os.environ["PREVIEW_APPROVED_IMAGE_ID"]) as (output, result):
            staged = RESULT.with_suffix(".partial")
            staged.write_text(json.dumps(result), encoding="utf-8")
            staged.replace(RESULT)
            try:
                with PreviewHttpServer(("127.0.0.1", PORT), partial(StaticPreview, directory=str(output))) as server:
                    server.timeout = 1
                    while time() < expires:
                        server.handle_request()
            except OSError:
                # HTTP 기동 실패에서도 빌드 증거를 남겨 호스트가 health 실패를 구분하도록 유지
                sleep(max(0, min(20, expires - time())))
                return 1
    except IsolationError:
        return BUILD_EXIT_CODES["isolation"]
    except BuildError as error:
        # 코드만 컨테이너 종료 상태에 담아 원시 Vite 출력이나 예외 내용을 노출하지 않음
        code = {"timeout": "build_timeout", "invalid_output": "output", "output_limit": "output"}.get(str(error), "vite")
        return BUILD_EXIT_CODES[code]
    except (OSError, ValueError, RuntimeError, KeyError, BadZipFile):
        return BUILD_EXIT_CODES["input"]
    return 0
