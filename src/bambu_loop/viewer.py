"""Loopback-only viewer. Never runs source, the slicer, or arbitrary filesystem operations."""

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .play_state import PlayState, SelectionConflict
from .viewer_bridge import ProjectProxy


def viewer_server(state: PlayState | ProjectProxy) -> tuple[ThreadingHTTPServer, str]:
    prefix = f"/{secrets.token_urlsafe(24)}/"
    project = isinstance(state, ProjectProxy)
    web = Path(__file__).parent / "web"
    assets = {
        file.name: file for file in web.iterdir() if file.suffix in {".html", ".js", ".css", ".svg"}
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            # Keep the private URL and any project data out of access logs.
            pass

        def respond(self, obj, code=200, mime="application/json"):
            data = obj if isinstance(obj, bytes) else json.dumps(obj, allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def route(self):
            if self.headers.get("Host") == host and self.path.startswith(prefix):
                return self.path[len(prefix) :].partition("?")[0] or (
                    "project.html" if project else "index.html"
                )
            return None

        def do_GET(self):
            route = self.route()
            if route in assets:
                file = assets[route]
                self.respond(
                    file.read_bytes(),
                    mime={
                        ".html": "text/html; charset=utf-8",
                        ".css": "text/css",
                        ".js": "text/javascript",
                        ".svg": "image/svg+xml",
                    }[file.suffix],
                )
            elif project:
                if route == "api/state":
                    key = "state"
                elif route and route.startswith(("api/scene/", "api/paths/")):
                    key = route.split("/", 2)[2]
                else:
                    return self.respond({}, 404)
                try:
                    data = state.read(key)
                except (ValueError, OSError, EOFError):
                    return self.respond({}, 404)
                self.respond(data)
            elif route == "api/state":
                self.respond(state.status())
            elif route and route.startswith(("api/fit/", "api/stand/", "api/plate/")):
                _, plate, revision = route.split("/", 2)
                try:
                    self.respond(
                        state.plate_download(revision, plate.title()),
                        mime="model/3mf",
                    )
                except (ValueError, OSError):
                    self.respond({"error": "No verified new 3MF for this revision."}, 409)
            elif route and route.startswith("api/scene/"):
                try:
                    self.respond(state.scene(route.removeprefix("api/scene/")))
                except (ValueError, OSError):
                    self.respond({"error": "Geometry unavailable or out of date."}, 409)
            else:
                self.respond({}, 404)

        def do_POST(self):
            route = self.route()
            if (
                project
                or route not in ("api/pins", "api/selection")
                or self.headers.get("Origin") != origin
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond({}, 403)
            try:
                length = int(self.headers["Content-Length"])
                if not 0 < length <= 16384:
                    return self.respond({}, 413)
                data = json.loads(self.rfile.read(length))
                if route == "api/selection":
                    return self.respond({"selection": state.select(data)})
                pin = state.save_pin(data)
            except SelectionConflict as exc:
                return self.respond({"error": str(exc)}, 409)
            except (TypeError, KeyError, ValueError, OverflowError) as exc:
                return self.respond({"error": str(exc)}, 400)
            self.respond(pin, 201)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = f"127.0.0.1:{server.server_port}"
    origin = f"http://{host}"
    return server, origin + prefix


def serve(workspace: Path, output: Path, state_class=PlayState):
    server, url = viewer_server(state_class(workspace, output))
    print(url, flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
