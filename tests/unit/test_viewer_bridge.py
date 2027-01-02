"""Exercise launcher cleanup and recoverable snapshot failures over the real IPC."""

import http.client
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from urllib.parse import urlsplit

import pytest

_WORKER = """
import json
import os
import signal
import sys
from pathlib import Path
from bambu_loop.viewer_bridge import ViewerLink

if os.environ['BRIDGE_TEST_IGNORE_TERM'] == '1':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)

calls = 0
def snapshot(key):
    global calls
    calls += 1
    if calls == 1:
        failure = os.environ['BRIDGE_TEST_ERROR']
        if failure == 'ValueError':
            return json.dumps({'value': float('nan')}, allow_nan=False).encode()
        if failure == 'TypeError':
            return json.dumps({'value': object()}, allow_nan=False).encode()
    return json.dumps({'ok': True, 'request': calls}).encode()

url = None
if os.environ['BRIDGE_TEST_OPEN_VIEWER'] == '1':
    url = ViewerLink().start(snapshot)
    if url is None:
        raise RuntimeError('The test viewer could not bind to loopback')
Path(os.environ['BRIDGE_TEST_READY']).write_text(json.dumps({'pid': os.getpid(), 'url': url}))
# Keep the worker alive while the test holds the launcher's stdin pipe open.
sys.stdin.buffer.read()
"""

_LAUNCHER = (
    "import os, sys\n"
    "from bambu_loop.viewer_bridge import run_with_viewer\n"
    f"sys.exit(run_with_viewer([sys.executable, '-c', {_WORKER!r}], dict(os.environ), 'project'))\n"
)


def _process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@contextmanager
def _bridge(tmp_path, *, open_viewer=True, ignore_term=False, error=""):
    """Own an isolated process group so failed assertions also reap test workers."""
    ready = tmp_path / "worker-ready.json"
    env = {
        **os.environ,
        "BRIDGE_TEST_READY": str(ready),
        "BRIDGE_TEST_OPEN_VIEWER": str(int(open_viewer)),
        "BRIDGE_TEST_IGNORE_TERM": str(int(ignore_term)),
        "BRIDGE_TEST_ERROR": error,
    }
    with (tmp_path / "bridge.stderr").open("wb") as stderr:
        process = subprocess.Popen(
            [sys.executable, "-c", _LAUNCHER],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None, "The test launcher exited before readiness"
                try:
                    worker = json.loads(ready.read_text())
                    break
                except (FileNotFoundError, json.JSONDecodeError):
                    assert time.monotonic() < deadline, "The test worker did not become ready"
                    time.sleep(0.01)
            yield process, worker
        finally:
            # The group contains only the launcher and its test worker. This also
            # handles an orphan left by a regression without closing stdin first.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=7)
            except subprocess.TimeoutExpired:
                pass
            finally:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
                process.stdin.close()


@pytest.mark.parametrize(
    ("open_viewer", "ignore_term"),
    [(False, False), (True, False), (True, True)],
    ids=["before-viewer-start", "active-viewer", "worker-ignores-sigterm"],
)
def test_sigterm_to_launcher_reaps_worker_with_stdin_open(tmp_path, open_viewer, ignore_term):
    with _bridge(tmp_path, open_viewer=open_viewer, ignore_term=ignore_term) as (launcher, worker):
        assert _process_exists(worker["pid"])
        assert launcher.stdin is not None and not launcher.stdin.closed
        launcher.send_signal(signal.SIGTERM)
        launcher.wait(timeout=10)
        assert launcher.returncode in {-signal.SIGTERM, 128 + signal.SIGTERM}
        assert not launcher.stdin.closed, "The test must keep worker stdin open through shutdown"
        assert not _process_exists(worker["pid"]), "SIGTERM to the launcher orphaned its worker"


def _state_request(url):
    address = urlsplit(url)
    assert address.scheme == "http" and address.hostname == "127.0.0.1"
    connection = http.client.HTTPConnection("127.0.0.1", address.port, timeout=3)
    try:
        connection.request("GET", address.path + "api/state")
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


@pytest.mark.parametrize("error", ["ValueError", "TypeError"])
def test_snapshot_serialization_failure_keeps_http_and_ipc_responsive(tmp_path, error):
    with _bridge(tmp_path, error=error) as (launcher, worker):
        # A failed snapshot follows the existing missing-asset response contract.
        assert _state_request(worker["url"])[0] == 404
        for request in (2, 3):
            status, state = _state_request(worker["url"])
            assert status == 200 and state == {"ok": True, "request": request}
        assert launcher.poll() is None and _process_exists(worker["pid"])
