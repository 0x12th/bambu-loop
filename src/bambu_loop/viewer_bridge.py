"""One private viewer per MCP process, started on demand.

Only the launcher listens on loopback. The network-denied worker exposes immutable
JSON snapshots over inherited pipes. Never unpickle messages across this boundary.
"""

import os
import re
import signal
import subprocess
import threading
from contextlib import ExitStack
from multiprocessing import Pipe
from pathlib import Path


class ProjectProxy:
    """The browser can request the public state or one opaque asset ID, never a path."""

    def __init__(self, requests, responses):
        self.requests = requests
        self.responses = responses
        self.lock = threading.Lock()

    def read(self, key: str) -> bytes:
        if key != "state" and not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("Invalid asset ID")
        with self.lock:
            self.requests.send_bytes(key.encode())
            data = self.responses.recv_bytes()
        if not data:
            raise ValueError("Expired asset")
        return data


def run_with_viewer(command: list[str], env: dict, mode: str):
    """Use stdio for MCP only. Tool discovery alone must never open a port."""
    with ExitStack() as stack:
        responses, send = Pipe(duplex=False)
        receive, requests = Pipe(duplex=False)
        for conn in (responses, send, receive, requests):
            stack.enter_context(conn)
        fds = (receive.fileno(), send.fileno())
        env["BAMBU_LOOP_PIPES"] = ",".join(map(str, fds))
        child = subprocess.Popen(command, env=env, pass_fds=fds)
        try:
            if threading.current_thread() is threading.main_thread():

                def terminate(signum, _frame):
                    raise SystemExit(128 + signum)

                previous = signal.signal(signal.SIGTERM, terminate)
                stack.callback(signal.signal, signal.SIGTERM, previous)
            receive.close()
            send.close()
            try:
                start = responses.recv_bytes(16)
            except EOFError:
                return child.wait()
            if start != b"start":
                raise ValueError("Invalid viewer request")
            from .viewer import viewer_server

            if mode == "project":
                state = ProjectProxy(requests, responses)
            else:
                from .play_state import PlayState

                state_class = PlayState
                if mode == "assembly":
                    from .assembly import AssemblyState

                    state_class = AssemblyState
                state = state_class(
                    Path(env["BAMBU_LOOP_WORKSPACE"]), Path(env["BAMBU_LOOP_OUTPUT"]) / mode
                )
            try:
                server, url = viewer_server(state)
            except OSError:
                # A headless host may forbid binding even a loopback socket.
                requests.send_bytes(b"")
                return child.wait()
            with server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    requests.send_bytes(url.encode())
                    return child.wait()
                finally:
                    server.shutdown()
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


class ViewerLink:
    def __init__(self):
        self.url = None
        self.channel = None
        if pipes := os.environ.pop("BAMBU_LOOP_PIPES", None):
            from multiprocessing.connection import Connection

            read, write = map(int, pipes.split(","))
            for fd in (read, write):
                os.set_inheritable(fd, False)
            self.channel = Connection(read, writable=False), Connection(write, readable=False)

    def start(self, snapshot) -> str | None:
        if self.channel is not None:
            requests, responses = self.channel
            self.channel = None
            try:
                responses.send_bytes(b"start")
                self.url = requests.recv_bytes(1024).decode() or None
            except (OSError, EOFError):
                return None
            if self.url:
                threading.Thread(
                    target=self._serve, args=(requests, responses, snapshot), daemon=True
                ).start()
        return self.url

    @staticmethod
    def _serve(requests, responses, snapshot):
        try:
            while True:
                key = requests.recv_bytes(64).decode("ascii")
                try:
                    data = snapshot(key)
                except (ValueError, TypeError):
                    data = b""
                responses.send_bytes(data)
        except (OSError, EOFError):
            return
