"""운영 Compose의 내부 HTTP 바인딩과 공식 Codex 콜백 전달"""

import ipaddress
import select
import socket
from contextlib import ExitStack, contextmanager
from socketserver import BaseRequestHandler, TCPServer, ThreadingMixIn
from threading import BoundedSemaphore, Thread
from time import monotonic
from typing import Iterator


CALLBACK_TIMEOUT_SECONDS = 5
CALLBACK_MAX_CONNECTIONS = 4


def runner_host(alias: str, *, compose_network: bool) -> str:
    """공급자별 내부 네트워크 주소를 확인하고 개발 기본 루프백 유지"""
    if not compose_network:
        return "127.0.0.1"
    host = ipaddress.IPv4Address(socket.gethostbyname(alias))
    if not host.is_private or host.is_loopback or host.is_unspecified or host.is_link_local:
        raise ValueError("실행기의 Compose 내부 주소를 확인해 주세요.")
    return str(host)


class CallbackRelay(ThreadingMixIn, TCPServer):
    """동시 처리와 실행 시간을 제한하는 고정 포트 콜백 전달 서버"""

    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], target_port: int) -> None:
        """공식 App Server 루프백의 고정 대상 포트 저장"""
        self.target_port = target_port
        self.slots = BoundedSemaphore(CALLBACK_MAX_CONNECTIONS)
        super().__init__(address, CallbackHandler)

    def process_request(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        """브라우저의 선행 연결이 다음 콜백을 지연하지 않도록 제한적으로 병렬 처리"""
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        """연결 정리 뒤 슬롯 반환"""
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        """인증 요청의 원문을 서비스 로그에 남기지 않고 연결 종료"""


class CallbackHandler(BaseRequestHandler):
    """브라우저와 공식 콜백 서버 사이의 바이트 전달"""

    server: CallbackRelay

    def handle(self) -> None:
        """양방향 전달과 반쪽 연결 종료를 고정 시간 안에서 처리"""
        deadline = monotonic() + CALLBACK_TIMEOUT_SECONDS
        # 브라우저가 실제 요청을 보낸 뒤 공식 리스너에 연결하여 빈 선행 연결 전달 방지
        readable, _, _ = select.select([self.request], [], [], CALLBACK_TIMEOUT_SECONDS)
        if not readable or not self.request.recv(1, socket.MSG_PEEK) or (remaining := deadline - monotonic()) <= 0:
            return
        with socket.create_connection(("127.0.0.1", self.server.target_port), timeout=min(1, remaining)) as upstream:
            peers = {self.request: upstream, upstream: self.request}
            while peers and (remaining := deadline - monotonic()) > 0:
                readable, _, _ = select.select(peers, [], [], remaining)
                for source in readable:
                    data = source.recv(16384)
                    destination = peers[source]
                    if data:
                        destination.settimeout(max(0.01, deadline - monotonic()))
                        destination.sendall(data)
                    else:
                        destination.shutdown(socket.SHUT_WR)
                        del peers[source]


@contextmanager
def codex_callback_relays(*, enabled: bool) -> Iterator[None]:
    """Compose에서만 게시된 포트를 공식 루프백 콜백에 연결하고 종료 시 회수"""
    with ExitStack() as cleanup:
        if enabled:
            for port in (1455, 1457):
                server = cleanup.enter_context(CallbackRelay(("0.0.0.0", port + 1000), port))
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
                thread.start()
                cleanup.callback(thread.join)
                cleanup.callback(server.shutdown)
        yield
