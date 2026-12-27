"""Start and stop an OpenAI-compatible LLM server as a managed subprocess.

The server is always started and stopped by this module so that the LLM and
the image model never run at the same time. Cleanup happens even on
exceptions and Ctrl+C via the context manager.
"""

import contextlib
import logging
import os
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import httpx

from comic.config import LlamaSettings

logger = logging.getLogger(__name__)

DEFAULT_START_TIMEOUT = 300.0
DEFAULT_POLL_INTERVAL = 1.0
STOP_TIMEOUT = 15.0


def build_command(settings: LlamaSettings) -> list[str]:
    """Return the command line for the configured LLM server."""
    if settings.server_type == "strata":
        if any(
            arg == "--port" or arg.startswith("--port=") for arg in settings.extra_args
        ):
            raise ValueError(
                "Strata extra_args must not contain --port; use llama.port"
            )
        # Strata's Python server receives its model and engine paths through
        # the run configuration in extra_args. The manager owns the port.
        return [
            settings.server_binary,
            *settings.extra_args,
            "--port",
            str(settings.port),
        ]

    return [
        settings.server_binary,
        "-m",
        settings.model_path,
        "--port",
        str(settings.port),
        "--ctx-size",
        str(settings.ctx_size),
        "--n-gpu-layers",
        str(settings.n_gpu_layers),
        "--n-cpu-moe",
        str(settings.n_cpu_moe),
        *settings.extra_args,
    ]


def health_url(port: int) -> str:
    """Return the LLM server health-check URL for a port."""
    return f"http://127.0.0.1:{port}/health"


def base_url(port: int) -> str:
    """Return the OpenAI-compatible API base URL for a port."""
    return f"http://127.0.0.1:{port}"


def _uses_process_group(process: subprocess.Popen[bytes]) -> bool:
    return bool(getattr(process, "_comic_process_group", False))


def _signal(process: subprocess.Popen[bytes], sig: signal.Signals) -> None:
    """Signal a managed process, including its children on POSIX."""
    if _uses_process_group(process) and os.name == "posix":
        try:
            os.killpg(process.pid, sig)
            return
        except ProcessLookupError:
            if process.poll() is not None:
                return
    if sig == signal.SIGTERM:
        process.terminate()
    else:
        process.kill()


def start(
    settings: LlamaSettings,
    *,
    timeout: float = DEFAULT_START_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    log_file: Path | None = None,
    client_factory: type[httpx.Client] = httpx.Client,
) -> subprocess.Popen[bytes]:
    """Start the LLM server and wait until its health endpoint answers.

    Terminates the process group and raises RuntimeError when the server exits
    early or does not become healthy in time.
    """
    command = build_command(settings)
    logger.info("starting LLM server: %s", " ".join(command))
    log_handle = None
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_file.open("ab", buffering=0)
        stdout: object = log_handle
        stderr: object = subprocess.STDOUT
    else:
        stdout = subprocess.DEVNULL
        stderr = subprocess.DEVNULL
    try:
        process = subprocess.Popen(
            command,
            cwd=settings.server_cwd or None,
            stdout=stdout,
            stderr=stderr,
            start_new_session=os.name == "posix",
        )
    finally:
        if log_handle is not None:
            log_handle.close()
    if os.name == "posix":
        # Remember that stop() may signal the whole process group. This also
        # cleans up Strata's resident engine child process.
        setattr(process, "_comic_process_group", True)

    url = health_url(settings.port)
    deadline = time.monotonic() + timeout
    try:
        with client_factory(timeout=5.0) as client:
            while True:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"LLM server exited early with code {process.returncode}"
                    )
                try:
                    response = client.get(url)
                    if response.status_code == 200:
                        logger.info(
                            "LLM server is ready at %s", base_url(settings.port)
                        )
                        return process
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"LLM server did not become healthy within {timeout} seconds"
                    )
                time.sleep(poll_interval)
    except BaseException:
        stop(process)
        raise


def stop(process: subprocess.Popen[bytes], *, timeout: float = STOP_TIMEOUT) -> None:
    """Terminate a managed LLM process and, on POSIX, its process group."""
    if process.poll() is not None and not _uses_process_group(process):
        return
    try:
        _signal(process, signal.SIGTERM)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            logger.warning("LLM server did not terminate, killing it")
            _signal(process, signal.SIGKILL)
            process.wait(timeout=timeout)
    finally:
        if _uses_process_group(process):
            # The parent can exit before Strata's resident engine. A final
            # group signal prevents that child from surviving the context.
            _signal(process, signal.SIGKILL)


@contextlib.contextmanager
def llm_server(
    settings: LlamaSettings,
    *,
    timeout: float = DEFAULT_START_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    log_file: Path | None = None,
    client_factory: type[httpx.Client] = httpx.Client,
) -> Iterator[str]:
    """Context manager that yields the API base URL and always stops it."""
    process = start(
        settings,
        timeout=timeout,
        poll_interval=poll_interval,
        log_file=log_file,
        client_factory=client_factory,
    )
    try:
        yield base_url(settings.port)
    finally:
        stop(process)
