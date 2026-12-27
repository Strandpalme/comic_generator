"""Startup helpers for the headless local web editor."""

import ipaddress
import logging
import sys

import uvicorn

from comic.config import Settings
from comic.web.app import create_app

logger = logging.getLogger(__name__)


def is_loopback_host(host: str) -> bool:
    """Return whether a configured host is a local loopback address."""
    if host.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_web_settings(settings: Settings) -> None:
    """Require a token and warn when the editor is not loopback-only."""
    if is_loopback_host(settings.web.host):
        return
    if not settings.web.token:
        raise ValueError(
            "web.token must be set when web.host is not a loopback address"
        )
    print(
        f"WARNING: web editor is bound to non-loopback host {settings.web.host!r}; "
        "use a token and a trusted network or an SSH tunnel.",
        file=sys.stderr,
    )


def run_web(settings: Settings, name: str) -> None:
    """Run the editor without opening a browser or assuming a display."""
    validate_web_settings(settings)
    application = create_app(settings, name)
    logger.info(
        "web editor for %s listening on %s:%s",
        name,
        settings.web.host,
        settings.web.port,
    )
    uvicorn.run(
        application,
        host=settings.web.host,
        port=settings.web.port,
        log_level="info",
    )
