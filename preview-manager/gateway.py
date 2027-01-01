"""Access 인증이 완료된 요청에만 격리 컨테이너의 정적 응답 전달"""

import argparse
import json
import os
import re
import subprocess
from http.server import BaseHTTPRequestHandler
from socket import socket
from socketserver import BaseServer
from time import time
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from build_static import OUTPUT_BYTES
from controller import ApiRejected, ControllerError, ManagerApi, inspect_run
from serve_static import PreviewHttpServer


CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; worker-src 'none'")
ASSET_COMMAND = ("import sys; sys.path.insert(0, '/app'); from serve_static import relay_asset; "
                 "raise SystemExit(relay_asset(*sys.argv[1:]))")


def asset_path(target: str) -> str:
    """브라우저 경로를 정규화하고 서버 주소·경로 이동·제어문자 입력 거절"""
    url = urlsplit(target)
    decoded = unquote(url.path, errors="strict")
    if (len(target) > 2048 or url.scheme or url.netloc or not decoded.startswith("/") or "\\" in decoded
        or "//" in decoded or any(part in (".", "..") for part in decoded.split("/"))
        or any(ord(char) < 32 or ord(char) == 127 for char in target + decoded)):
        raise ValueError
    return quote(decoded, safe="/")


def read_asset(grant: dict, method: str, path: str) -> tuple[str, int, bytes] | None:
    """고정 실행만 조회하며 브라우저 헤더와 인증 정보는 컨테이너로 전달하지 않음"""
    name = f"pao-preview-{grant['run_id']}"
    if not inspect_run(name, grant):
        raise LookupError
    # 고정 Python 코드와 개별 argv만 사용. 셸 및 브라우저 임의 헤더 전달 차단.
    proof = [grant[field] for field in ("task_id", "content_sha256", "builder_image_id", "output_sha256")]
    response = subprocess.run(
        ["docker", "exec", name, "/usr/local/bin/python", "-I", "-B", "-c", ASSET_COMMAND, method, path, *proof],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True,
    )
    metadata, delimiter, body = response.stdout.partition(b"\n")
    if not delimiter or len(metadata) > 256 or len(body) > OUTPUT_BYTES:
        raise ControllerError
    headers = json.loads(metadata)
    if headers is None:
        return None
    mime, length = headers["type"], headers["length"]
    if (not re.fullmatch(r"[\w.+-]+/[\w.+-]+", mime, re.ASCII)
        or type(length) is not int or not 0 <= length <= OUTPUT_BYTES or len(body) != (length if method == "GET" else 0)):
        raise ControllerError
    return mime, length, body


class PreviewGateway(BaseHTTPRequestHandler):
    """Preview 전용 호스트의 GET·HEAD 처리 및 응답 헤더 제한"""

    def __init__(self, request: socket, client_address: tuple[str, int], server: BaseServer, *, api: ManagerApi) -> None:
        """신뢰된 내부 API 채널 연결"""
        self.api = api
        super().__init__(request, client_address, server)

    def log_message(self, format: str, *args: object) -> None:
        """인증 헤더와 원본 경로를 호스트 로그에 남기지 않음"""

    def end_headers(self) -> None:
        """응답 캐시·iframe·다른 origin의 에셋 사용 차단"""
        for key, value in {
            "Cache-Control": "private, no-store", "Content-Security-Policy": CSP,
            "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin", "Origin-Agent-Cluster": "?1",
        }.items():
            self.send_header(key, value)
        super().end_headers()

    def do_GET(self) -> None:
        """인증과 실행 확인 후 산출물 응답"""
        self._deliver()

    def do_HEAD(self) -> None:
        """인증과 실행 확인 후 산출물 헤더 응답"""
        self._deliver()

    def _deliver(self) -> None:
        """모든 요청에 Access와 현재 정책을 확인하고 고정 실행에만 연결"""
        hosts = self.headers.get_all("Host", [])
        assertions = self.headers.get_all("Cf-Access-Jwt-Assertion", [])
        if len(assertions) != 1 or not re.fullmatch(r"[A-Za-z0-9_.-]{1,12000}", assertions[0]):
            self.send_error(401)
            return
        try:
            if len(hosts) != 1 or len(hosts[0]) > 253:
                raise ValueError
            host = hosts[0].lower()
            run_id = host.split(".", 1)[0]
            if str(UUID(run_id)) != run_id:
                raise ValueError
            path = asset_path(self.path)
        except ValueError:
            self.send_error(404)
            return
        try:
            grant = self.api.post("access", {"run_id": run_id, "host": host}, assertion=assertions[0])
            if not grant or grant["run_id"] != run_id:
                raise LookupError
            asset = read_asset(grant, self.command, path)
            if asset is None or grant["expires_at"] <= time():
                raise LookupError
        except ApiRejected as error:
            self.send_error(error.status if error.status in (401, 403, 404) else 503)
            return
        except LookupError:
            self.send_error(404)
            return
        except (ControllerError, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            self.send_error(503)
            return
        mime, length, body = asset
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)


def main() -> int:
    """신뢰된 Tunnel 커넥터가 접근하는 명시적 호스트 인터페이스에서 실행"""
    parser = argparse.ArgumentParser(description="인증된 Preview 호스트 게이트웨이")
    parser.add_argument("--api-origin", required=True)
    parser.add_argument("--bind", required=True)
    parser.add_argument("--port", type=int, default=8079)
    args = parser.parse_args()
    if args.bind in ("0.0.0.0", "::", ""):
        parser.error("Tunnel 커넥터에만 연결된 인터페이스를 지정해 주세요.")
    api = ManagerApi(args.api_origin, os.environ["PREVIEW_MANAGER_TOKEN"])

    def handler(request: socket, client_address: tuple[str, int], server: BaseServer) -> PreviewGateway:
        """서버에 내부 API 인증을 주입한 전용 요청 처리기 생성"""
        return PreviewGateway(request, client_address, server, api=api)

    with PreviewHttpServer((args.bind, args.port), handler) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
