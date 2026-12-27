import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from comic.config import LlamaSettings
from comic.llm_server import (
    base_url,
    build_command,
    health_url,
    llm_server,
    start,
    stop,
)

FAKE_SERVER = """
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

port = int(sys.argv[sys.argv.index("--port") + 1])
time.sleep(float(os.environ.get("LLM_FAKE_DELAY", "0")))

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_response(404)
            self.end_headers()
            return
        body = b'{"status": "ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

print("fake llm ready", flush=True)
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _settings(tmp_path: Path, port: int) -> LlamaSettings:
    script = tmp_path / "fake_llm.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    return LlamaSettings(
        server_binary=sys.executable,
        model_path="unused.gguf",
        server_type="strata",
        server_cwd=str(tmp_path),
        port=port,
        ctx_size=128,
        n_gpu_layers=-1,
        n_cpu_moe=0,
        extra_args=[str(script)],
    )


def test_build_command_for_llama_server() -> None:
    settings = LlamaSettings(
        server_binary="/usr/bin/llama-server",
        model_path="/models/qwen.gguf",
        port=8080,
        ctx_size=8192,
        n_gpu_layers=-1,
        n_cpu_moe=2,
        extra_args=["--flash-attn", "on"],
    )

    assert build_command(settings) == [
        "/usr/bin/llama-server",
        "-m",
        "/models/qwen.gguf",
        "--port",
        "8080",
        "--ctx-size",
        "8192",
        "--n-gpu-layers",
        "-1",
        "--n-cpu-moe",
        "2",
        "--flash-attn",
        "on",
    ]


def test_build_command_for_strata_appends_configured_port() -> None:
    settings = LlamaSettings(
        server_binary="/strata/python",
        model_path="/models/trunk.gguf",
        server_type="strata",
        server_cwd="/strata",
        port=8080,
        ctx_size=262144,
        n_gpu_layers=-1,
        n_cpu_moe=0,
        extra_args=["server.py", "--engine", "strata"],
    )

    assert build_command(settings) == [
        "/strata/python",
        "server.py",
        "--engine",
        "strata",
        "--port",
        "8080",
    ]


def test_strata_rejects_a_duplicate_port_argument() -> None:
    settings = LlamaSettings(
        server_binary="python",
        model_path="model.gguf",
        server_type="strata",
        port=8080,
        ctx_size=128,
        n_gpu_layers=-1,
        n_cpu_moe=0,
        extra_args=["server.py", "--port", "9999"],
    )

    with pytest.raises(ValueError, match="must not contain --port"):
        build_command(settings)

    settings.extra_args = ["server.py", "--port=9999"]
    with pytest.raises(ValueError, match="must not contain --port"):
        build_command(settings)


def test_start_waits_until_healthy_and_stop_terminates(tmp_path: Path) -> None:
    port = _free_port()
    settings = _settings(tmp_path, port)

    process = start(settings, timeout=10.0, poll_interval=0.1)
    try:
        assert process.poll() is None
        assert httpx.get(health_url(port), timeout=2.0).status_code == 200
    finally:
        stop(process)
    assert process.poll() is not None


def test_start_raises_when_process_exits_early(tmp_path: Path) -> None:
    settings = _settings(tmp_path, _free_port())
    script = tmp_path / "fake_llm.py"
    script.write_text("import sys; sys.exit(3)\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="exited early"):
        start(settings, timeout=5.0, poll_interval=0.1)


def test_start_raises_on_timeout_and_kills_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_FAKE_DELAY", "60")
    settings = _settings(tmp_path, _free_port())

    with pytest.raises(RuntimeError, match="did not become healthy"):
        start(settings, timeout=0.5, poll_interval=0.1)


def test_context_manager_stops_server_on_exception(tmp_path: Path) -> None:
    port = _free_port()
    settings = _settings(tmp_path, port)

    with pytest.raises(ValueError, match="boom"):
        with llm_server(settings, timeout=10.0, poll_interval=0.1) as url:
            assert url == base_url(port)
            raise ValueError("boom")

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            httpx.get(base_url(port), timeout=0.2)
        except httpx.HTTPError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("fake LLM server is still running after the context manager")


def test_start_writes_log_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path, _free_port())
    log_file = tmp_path / "logs" / "llm.log"

    process = start(settings, timeout=10.0, poll_interval=0.1, log_file=log_file)
    try:
        assert process.poll() is None
    finally:
        stop(process)

    assert "fake llm ready" in log_file.read_text(encoding="utf-8")


def test_stop_is_idempotent_for_finished_process() -> None:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(timeout=10)
    stop(process)
    stop(process)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_stop_kills_strata_child_process_group(tmp_path: Path) -> None:
    child_pid_file = tmp_path / "child.pid"
    script = tmp_path / "fake_llm_with_child.py"
    script.write_text(
        """import os
import subprocess
import sys
from pathlib import Path

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path(os.environ["LLM_CHILD_PID_FILE"]).write_text(str(child.pid))
"""
        + FAKE_SERVER,
        encoding="utf-8",
    )
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("LLM_CHILD_PID_FILE", str(child_pid_file))
    try:
        settings = _settings(tmp_path, _free_port())
        settings.extra_args = [str(script)]
        process = start(settings, timeout=10.0, poll_interval=0.1)
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    finally:
        if "process" in locals():
            stop(process)
        monkeypatch.undo()

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(child_pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        state = result.stdout.strip()
        if not state or state.startswith("Z"):
            break
        time.sleep(0.1)
    else:
        pytest.fail(f"LLM child process {child_pid} is still running")
