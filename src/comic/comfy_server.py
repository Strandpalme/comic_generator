"""Start and stop the headless ComfyUI server as a managed subprocess.

The server is always started and stopped by this module so that the LLM and
the image model never run at the same time. Cleanup happens even on
exceptions and Ctrl+C via the context manager.
"""

import contextlib
import logging
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import httpx

from comic.config import ComfySettings

logger = logging.getLogger(__name__)

DEFAULT_START_TIMEOUT = 300.0
DEFAULT_POLL_INTERVAL = 1.0
STOP_TIMEOUT = 15.0


def health_url(port: int) -> str:
    """Return the ComfyUI health-check URL for a port."""
    return f"http://127.0.0.1:{port}/system_stats"


def build_command(settings: ComfySettings) -> list[str]:
    """Return the command line that starts ComfyUI from its directory."""
    python = settings.python or "python3"
    return [python, "main.py", "--port", str(settings.port), *settings.extra_args]


def with_input_directory(
    settings: ComfySettings, directory: str | Path
) -> ComfySettings:
    """Return ComfyUI settings with a project-local input directory.

    Any existing input-directory argument is replaced so reference images are
    always read from the project rather than from an outside directory.
    """
    extra_args: list[str] = []
    skip_value = False
    for argument in settings.extra_args:
        if skip_value:
            skip_value = False
            continue
        if argument == "--input-directory":
            skip_value = True
            continue
        if argument.startswith("--input-directory="):
            continue
        extra_args.append(argument)
    absolute_directory = Path(directory).expanduser().resolve()
    extra_args.extend(["--input-directory", str(absolute_directory)])
    return settings.model_copy(update={"extra_args": extra_args})


def start(
    settings: ComfySettings,
    *,
    timeout: float = DEFAULT_START_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    log_file: Path | None = None,
    client_factory: type[httpx.Client] = httpx.Client,
) -> subprocess.Popen[bytes]:
    """Start ComfyUI and wait until its API answers.

    Terminates the process and raises RuntimeError when it exits early or
    does not become healthy in time.
    """
    command = build_command(settings)
    logger.info("starting ComfyUI: %s", " ".join(command))
    log_handle = None
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_handle = log_file.open("ab", buffering=0)
        stdout: object = log_handle
        stderr: object = subprocess.STDOUT
    else:
        stdout = subprocess.DEVNULL
        stderr = subprocess.DEVNULL
    process = subprocess.Popen(
        command,
        cwd=settings.dir,
        stdout=stdout,
        stderr=stderr,
    )
    if log_handle is not None:
        log_handle.close()
    url = health_url(settings.port)
    deadline = time.monotonic() + timeout
    try:
        with client_factory(timeout=5.0) as client:
            while True:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"ComfyUI exited early with code {process.returncode}"
                    )
                try:
                    response = client.get(url)
                    if response.status_code == 200:
                        logger.info("ComfyUI is ready at %s", url)
                        return process
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"ComfyUI did not become healthy within {timeout} seconds"
                    )
                time.sleep(poll_interval)
    except BaseException:
        stop(process)
        raise


def stop(process: subprocess.Popen[bytes], *, timeout: float = STOP_TIMEOUT) -> None:
    """Terminate a ComfyUI process, escalating to kill on timeout."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        logger.warning("ComfyUI did not terminate, killing it")
        process.kill()
        process.wait(timeout=timeout)


@contextlib.contextmanager
def comfy_server(
    settings: ComfySettings,
    *,
    timeout: float = DEFAULT_START_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    log_file: Path | None = None,
    client_factory: type[httpx.Client] = httpx.Client,
) -> Iterator[str]:
    """Context manager that yields the ComfyUI base URL and always stops it."""
    process = start(
        settings,
        timeout=timeout,
        poll_interval=poll_interval,
        log_file=log_file,
        client_factory=client_factory,
    )
    try:
        yield health_url(settings.port).removesuffix("/system_stats")
    finally:
        stop(process)
