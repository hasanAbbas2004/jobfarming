"""The HTTP adapter: turns real requests into `Request`s for `App.handle`. Kept thin, since the routes are what's tested."""

import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from jobfarming.app.core import App, Request

HOST = "127.0.0.1"  # this computer only, never the network
DEFAULT_PORT = 8765
MAX_BODY = 10 * 1024 * 1024  # a CV upload fits; nothing bigger is read


def _handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "jobfarming"
        sys_version = ""

        def _respond(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self.send_error(413, "Too large")
                return
            body = self.rfile.read(length) if length else b""
            response = app.handle(Request(self.command, self.path, dict(self.headers.items()), body))
            self.send_response(response.status)
            for name, value in response.headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(response.body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")  # the start address carries the token
            self.end_headers()
            self.wfile.write(response.body)

        do_GET = do_POST = _respond

        def log_message(self, format, *args):
            pass  # requests are not printed: the start address carries the token

    return Handler


def _server(app_for_port, port: int | None) -> tuple[ThreadingHTTPServer, App]:
    """Bind the given port, or 8765 and the next free ones after it."""
    tries = [port] if port is not None else range(DEFAULT_PORT, DEFAULT_PORT + 20)
    error: OSError | None = None
    for candidate in tries:
        app = app_for_port(candidate)
        try:
            return ThreadingHTTPServer((HOST, candidate), _handler(app)), app
        except OSError as e:
            error = e
    raise error  # type: ignore[misc]


def serve(root: Path, port: int | None = None, open_browser: bool = True) -> None:
    token = secrets.token_urlsafe(32)
    server, app = _server(lambda p: App(root, token, port=p), port)
    address = f"http://{HOST}:{app.port}/?token={token}"
    print(f"jobfarming is running at {address}", flush=True)
    print("Keep this window open while you use it. Press Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
