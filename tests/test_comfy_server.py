import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from comic.comfy_server import build_command, comfy_server, health_url, start, stop
from comic.config import ComfyNodes, ComfySettings, NodeMapping

FAKE_MAIN = """
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

print("fake comfyui starting", flush=True)
port = int(sys.argv[sys.argv.index("--port") + 1])
time.sleep(float(os.environ.get("COMFY_FAKE_DELAY", "0")))

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

print("fake comfyui ready", flush=True)
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _settings(tmp_path: Path, port: int) -> ComfySettings:
    (tmp_path / "main.py").write_text(FAKE_MAIN, encoding="utf-8")
    return ComfySettings(
        dir=str(tmp_path),
        port=port,
        python=sys.executable,
        workflow="wf.json",
        nodes=_nodes(),
    )


def _nodes() -> ComfyNodes:
    mapping = NodeMapping(node="6", input="text")
    return ComfyNodes(
        positive_prompt=mapping,
        seed=mapping,
        width=mapping,
        height=mapping,
        filename_prefix=mapping,
    )


def test_build_command_uses_configured_python_and_extra_args() -> None:
    settings = ComfySettings(
        dir="/tmp/comfy",
        port=8188,
        python="/venv/bin/python",
        extra_args=["--lowvram"],
        workflow="wf.json",
        nodes=_nodes(),
    )
    assert build_command(settings) == [
        "/venv/bin/python",
        "main.py",
        "--port",
        "8188",
        "--lowvram",
    ]


def test_build_command_defaults_to_python3() -> None:
    settings = ComfySettings(
        dir="/tmp/comfy", port=1, workflow="wf.json", nodes=_nodes()
    )
    assert build_command(settings)[0] == "python3"


def test_start_waits_until_healthy_and_stop_terminates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMFY_FAKE_DELAY", "1.0")
    port = _free_port()
    settings = _settings(tmp_path, port)

    process = start(settings, timeout=15.0, poll_interval=0.2)
    try:
        assert process.poll() is None
        with httpx.Client(timeout=5.0) as client:
            assert client.get(health_url(port)).status_code == 200
    finally:
        stop(process)
    assert process.poll() is not None


def test_start_raises_when_process_exits_early(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("import sys; sys.exit(3)\n", encoding="utf-8")
    settings = ComfySettings(
        dir=str(tmp_path),
        port=_free_port(),
        python=sys.executable,
        workflow="wf.json",
        nodes=_nodes(),
    )

    with pytest.raises(RuntimeError, match="exited early"):
        start(settings, timeout=5.0, poll_interval=0.1)


def test_start_raises_on_timeout_and_kills_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMFY_FAKE_DELAY", "60")
    settings = _settings(tmp_path, _free_port())

    with pytest.raises(RuntimeError, match="did not become healthy"):
        start(settings, timeout=0.5, poll_interval=0.1)


def test_context_manager_stops_server_on_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("COMFY_FAKE_DELAY", raising=False)
    port = _free_port()
    settings = _settings(tmp_path, port)

    with pytest.raises(ValueError, match="boom"):
        with comfy_server(settings, timeout=10.0, poll_interval=0.2) as base_url:
            assert base_url == f"http://127.0.0.1:{port}"
            raise ValueError("boom")

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            httpx.get(f"http://127.0.0.1:{port}/", timeout=1.0)
        except httpx.HTTPError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("fake ComfyUI is still running after the context manager")


def test_start_writes_log_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COMFY_FAKE_DELAY", raising=False)
    settings = _settings(tmp_path, _free_port())
    log_file = tmp_path / "logs" / "comfy.log"

    process = start(settings, timeout=10.0, poll_interval=0.2, log_file=log_file)
    try:
        assert process.poll() is None
    finally:
        stop(process)

    assert "fake comfyui ready" in log_file.read_text(encoding="utf-8")


def test_stop_is_idempotent_for_finished_process() -> None:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(timeout=10)
    stop(process)
    stop(process)
