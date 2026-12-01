"""A real HTTP server standing in for the SocialMCP API. Routes answer in the order they were added."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import parse_qsl, urlsplit


@dataclass
class Seen:
    method: str
    path: str
    raw_query: str
    query: Dict[str, str]
    headers: Dict[str, str]  # lower-case names
    body: bytes
    json: Any = None
    header_lists: Dict[str, List[str]] = field(default_factory=dict)  # every value sent, by lower-case name


@dataclass
class Reply:
    status: int = 200
    body: Any = field(default_factory=dict)
    headers: Dict[str, str] = field(default_factory=dict)
    raw: Optional[bytes] = None  # sent as-is instead of JSON
    content_type: str = "application/json"
    drip: float = 0  # seconds between the body's bytes (a slow server)


DROP = "drop"  # close the connection without answering
HANG = "hang"  # never answer

Handler = Callable[[Seen], Union[Reply, str]]


@dataclass
class _Route:
    method: str
    path: Union[str, re.Pattern[str]]
    handler: Handler
    times: float


class FakeApi:
    def __init__(self) -> None:
        self.seen: List[Seen] = []
        self._routes: List[_Route] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        fake = self

        class RequestHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _handle(self) -> None:
                fake._serve(self)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True)
        self._thread.start()
        port = self._server.server_address[1]
        self.origin = f"http://127.0.0.1:{port}"
        self.url = f"{self.origin}/api/v1"

    def on(
        self,
        method: str,
        path: Union[str, re.Pattern[str]],
        handler: Union[Handler, Reply, str],
        times: float = float("inf"),
    ) -> None:
        """Answer ``times`` requests (default: every request) to method + path."""
        h: Handler = handler if callable(handler) else (lambda _s, r=handler: r)  # type: ignore[misc]
        with self._lock:
            self._routes.append(_Route(method, path, h, times))

    def close(self) -> None:
        self._stop.set()
        self._server.shutdown()
        self._server.server_close()

    # The server side.

    def _serve(self, req: BaseHTTPRequestHandler) -> None:
        url = urlsplit(req.path)
        headers = {k.lower(): v for k, v in req.headers.items()}
        body = _read_body(req, headers)
        s = Seen(req.command, url.path, url.query, dict(parse_qsl(url.query)), headers, body)
        for k, v in req.headers.items():
            s.header_lists.setdefault(k.lower(), []).append(v)
        if headers.get("content-type", "").startswith("application/json"):
            s.json = json.loads(body)
        with self._lock:
            self.seen.append(s)
            route = next((r for r in self._routes if r.method == s.method and _matches(r.path, s.path)), None)
            if route is not None:
                route.times -= 1
                if route.times <= 0:
                    self._routes.remove(route)
        reply = (
            route.handler(s)
            if route
            else Reply(404, {"error": {"code": "no_route", "message": f"{s.method} {s.path}"}})
        )
        if reply == DROP:
            req.close_connection = True
            req.connection.close()
            return
        if reply == HANG:
            self._stop.wait(10)
            return
        assert isinstance(reply, Reply)
        data = reply.raw if reply.raw is not None else json.dumps(reply.body).encode()
        req.send_response(reply.status)
        req.send_header("Content-Type", reply.content_type)
        req.send_header("Content-Length", str(len(data)))
        for k, v in reply.headers.items():
            req.send_header(k, v)
        req.end_headers()
        if not reply.drip:
            req.wfile.write(data)
            return
        for i in range(len(data)):
            if self._stop.wait(reply.drip):
                return
            try:
                req.wfile.write(data[i : i + 1])
                req.wfile.flush()
            except OSError:  # the client gave up
                return


def _matches(pattern: Union[str, re.Pattern[str]], path: str) -> bool:
    return pattern == path if isinstance(pattern, str) else bool(pattern.search(path))


def _read_body(req: BaseHTTPRequestHandler, headers: Dict[str, str]) -> bytes:
    if headers.get("transfer-encoding", "").lower() == "chunked":
        out = b""
        while True:
            size = int(req.rfile.readline().strip(), 16)
            if size == 0:
                req.rfile.readline()
                return out
            out += req.rfile.read(size)
            req.rfile.readline()
    length = int(headers.get("content-length") or 0)
    return req.rfile.read(length) if length else b""


def post(**over: Any) -> Dict[str, Any]:
    """A post as the API sends it."""
    return {
        "id": "pst_1",
        "status": "scheduled",
        "kind": "post",
        "parts": [{"text": "hello"}],
        "scheduledAt": "2030-01-01T09:00:00.000Z",
        "slotAt": None,
        "splitFrom": None,
        "publishedAt": None,
        "updatedAt": "2029-12-01T09:00:00.000Z",
        "createdVia": "api",
        "createdByAgent": None,
        "needsApproval": False,
        "targets": [],
        **over,
    }


def target(**over: Any) -> Dict[str, Any]:
    return {
        "id": "tgt_1",
        "accountId": "acc_1",
        "network": "x",
        "account": "@me",
        "status": "published",
        "parts": [{"text": "hello", "mediaIds": ["med_1"]}],
        "url": "https://x.com/me/status/1",
        "partsPublished": 1,
        "error": None,
        "attempts": 1,
        "nextAttemptAt": None,
        "publishedAt": "2030-01-01T09:00:02.000Z",
        **over,
    }


def upload_link(origin: str, size: int, part_size: int, parts: int, upload_id: str = "upl_9") -> Dict[str, Any]:
    """An upload link as POST /uploads sends it."""
    return {
        "id": upload_id,
        "mediaId": "med_vid",
        "size": size,
        "partSize": part_size,
        "parts": parts,
        "uploadUrl": f"{origin}/u/{upload_id}",
        "expiresAt": "2030-01-02T00:00:00.000Z",
    }
