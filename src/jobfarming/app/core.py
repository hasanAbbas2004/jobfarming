"""Requests in, responses out: the app's safety checks and routes, with no sockets (server.py adapts it to HTTP)."""

import html
import secrets
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jobfarming.app import pages

COOKIE = "jobfarming"
STATIC_FOLDER = Path(__file__).parent / "static"
STATIC = {"app.css": "text/css; charset=utf-8"}  # served by these names only, never a path from the request


@dataclass(frozen=True)
class Request:
    method: str
    target: str  # the path with its query, as sent
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def header(self, name: str) -> str:
        for key, value in self.headers.items():
            if key.lower() == name.lower():
                return value
        return ""


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


class App:
    def __init__(self, root: Path, token: str, port: int):
        self.root = Path(root)
        self.token = token
        self.port = port

    def handle(self, request: Request) -> Response:
        hosts = (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
        if request.header("Host") not in hosts:
            return _refused(f"Open the app at http://127.0.0.1:{self.port}/, the address it printed when it started.")
        if request.method != "GET" and request.header("Origin") not in {f"http://{h}" for h in hosts}:
            return _refused("Changes are taken only from the app's own pages. Reload the page and try again.")
        url = urlsplit(request.target)
        if parse_qs(url.query).get("token") == [self.token]:
            cookie = f"{COOKIE}={self.token}; HttpOnly; SameSite=Strict; Path=/"
            return Response(303, headers={"Location": url.path or "/", "Set-Cookie": cookie})
        if not self._has_token(request):
            return _refused(
                "This page needs the address the app printed when it started. "
                "Open that address, or stop the app and start it again with `uv run jobfarming app`."
            )
        if request.method == "GET" and url.path == "/":
            return _page(pages.today(self.root))
        if url.path == "/settings/health":
            if request.method == "POST":  # Run again: the page checks afresh on every load
                return Response(303, headers={"Location": "/settings/health"})
            return _page(pages.health(self.root))
        if request.method == "GET":
            if url.path == "/settings":
                return _page(pages.settings())
            if url.path.strip("/") in pages.COMING:
                return _page(pages.coming(url.path.strip("/")))
            if url.path.startswith("/static/") and url.path.removeprefix("/static/") in STATIC:
                name = url.path.removeprefix("/static/")
                return Response(200, (STATIC_FOLDER / name).read_bytes(), {"Content-Type": STATIC[name]})
        return _page(pages.not_found(), 404)

    def _has_token(self, request: Request) -> bool:
        cookies = SimpleCookie()
        try:
            cookies.load(request.header("Cookie"))
        except CookieError:
            return False
        sent = cookies.get(COOKIE)
        return sent is not None and secrets.compare_digest(sent.value, self.token)


HTML = {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


def _page(text: str, status: int = 200) -> Response:
    return Response(status, text.encode("utf-8"), dict(HTML))


def _refused(fix: str) -> Response:
    body = f"<!doctype html><meta charset=utf-8><title>jobfarming</title><p>{html.escape(fix)}</p>"
    return Response(403, body.encode("utf-8"), {"Content-Type": "text/html; charset=utf-8"})
