"""FastAPI backend for the local web arrangement editor."""

import base64
import binascii
import logging
import secrets
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from comic.compose import compose_project_page
from comic.config import Settings
from comic.paths import page_dir, project_dir
from comic.prompts import load_characters
from comic.render import build_panel_specs, render_project
from comic.schema import Page
from comic.status import project_status
from comic.web.editor import (
    find_panel,
    layout_payload,
    read_page,
    read_project,
    safe_project_image,
    write_page,
)

logger = logging.getLogger(__name__)
STATIC_ROOT = (Path(__file__).parent / "static").resolve()


class RenderRequest(BaseModel):
    """Optional seed change for a web-triggered panel render."""

    seed: int | None = Field(default=None, ge=0)


def _basic_token(header: str) -> str:
    scheme, _, credentials = header.partition(" ")
    if scheme.lower() == "bearer":
        return credentials
    if scheme.lower() != "basic":
        return ""
    try:
        decoded = base64.b64decode(credentials, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return ""
    if ":" not in decoded:
        return ""
    return decoded.split(":", 1)[1]


def _request_token(request: Request) -> str:
    header_token = request.headers.get("x-comic-token")
    if header_token is not None:
        return header_token
    authorization = request.headers.get("authorization", "")
    if authorization:
        return _basic_token(authorization)
    return request.cookies.get("comic_token", "")


def _versioned_url(path: Path, url: str) -> str:
    return f"{url}?v={path.stat().st_mtime_ns}"


def _page_payload(
    settings: Settings, root: Path, name: str, number: int
) -> dict[str, Any]:
    project = read_project(root)
    page = read_page(root, number)
    if page.page != number:
        raise ValueError(f"plan page {page.page} does not match directory {number}")
    characters = load_characters(root)
    page_root = page_dir(root, number)
    specs = build_panel_specs(
        project,
        page,
        characters,
        page_root,
        max_pixels=settings.defaults.render_max_pixels,
        multiple=settings.defaults.render_multiple,
        references_enabled=bool(settings.comfy.reference_workflow),
    )
    specs_by_id = {spec.panel_id: spec for spec in specs}
    panels: list[dict[str, Any]] = []
    for panel in page.panels:
        spec = specs_by_id[panel.id]
        image_url = None
        if spec.image_path.is_file():
            image_url = _versioned_url(
                spec.image_path,
                f"/api/pages/{number:02d}/panels/{panel.id}/image",
            )
        panels.append(
            {
                "id": panel.id,
                "prompt": spec.prompt,
                "negative_prompt": spec.negative_prompt,
                "width": spec.width,
                "height": spec.height,
                "seed": spec.seed,
                "rendered": spec.image_path.is_file(),
                "image_url": image_url,
            }
        )
    composed_path = page_root / "page.png"
    composed_url = None
    if composed_path.is_file():
        composed_url = _versioned_url(composed_path, f"/api/pages/{number:02d}/image")
    return {
        "name": name,
        "project": project.model_dump(mode="json"),
        "page": page.model_dump(mode="json"),
        "layouts": layout_payload(),
        "panels": panels,
        "page_image_url": composed_url,
    }


def create_app(settings: Settings, name: str) -> FastAPI:
    """Create an authenticated editor app for one existing project."""
    root = project_dir(settings.paths.projects_root, name).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"project not found: {root}")
    application = FastAPI(
        title=f"Comic editor: {name}",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.state.settings = settings
    application.state.project_name = name
    application.state.project_root = root
    application.state.render_lock = threading.Lock()

    @application.middleware("http")
    async def authenticate(request: Request, call_next: Any) -> Response:
        expected = settings.web.token
        if expected:
            supplied = _request_token(request)
            if not supplied or not secrets.compare_digest(
                supplied.encode("utf-8"), expected.encode("utf-8")
            ):
                return Response(
                    status_code=401,
                    content="authentication required",
                    media_type="text/plain",
                    headers={"WWW-Authenticate": 'Basic realm="comic"'},
                )
        return await call_next(request)

    @application.exception_handler(FileNotFoundError)
    async def not_found(_: Request, error: FileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @application.exception_handler(ValueError)
    async def bad_request(_: Request, error: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @application.exception_handler(IndexError)
    async def bad_slot(_: Request, error: IndexError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @application.exception_handler(ValidationError)
    async def invalid_json(_: Request, error: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(error)})

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_ROOT / "index.html")

    @application.get("/static/{file_path:path}", include_in_schema=False)
    def static_file(file_path: str) -> FileResponse:
        candidate = (STATIC_ROOT / file_path).resolve()
        if not candidate.is_relative_to(STATIC_ROOT) or not candidate.is_file():
            raise FileNotFoundError(f"static file not found: {file_path}")
        return FileResponse(candidate)

    @application.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @application.get("/api/state")
    def state() -> dict[str, Any]:
        report = project_status(settings.paths.projects_root, name)
        return {
            "name": name,
            "title": report.title,
            "pages": [asdict(page) for page in report.pages],
            "layouts": layout_payload(),
        }

    @application.get("/api/pages/{page_number}")
    def get_page(page_number: int) -> dict[str, Any]:
        return _page_payload(settings, root, name, page_number)

    @application.put("/api/pages/{page_number}")
    def put_page(page_number: int, page: Page) -> dict[str, bool]:
        if page.page != page_number:
            raise ValueError("page number in plan does not match URL")
        write_page(root, page)
        return {"ok": True}

    @application.post("/api/pages/{page_number}/compose")
    def compose(page_number: int) -> dict[str, str]:
        output = compose_project_page(
            projects_root=settings.paths.projects_root,
            name=name,
            page_number=page_number,
            font_path=settings.defaults.font_path,
        )
        return {
            "page_image_url": _versioned_url(
                output, f"/api/pages/{page_number:02d}/image"
            )
        }

    @application.post("/api/pages/{page_number}/panels/{panel_id}/render")
    def render_panel(
        page_number: int,
        panel_id: str,
        payload: RenderRequest | None = None,
    ) -> dict[str, Any]:
        lock = application.state.render_lock
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="another render is running")
        try:
            page = read_page(root, page_number)
            if page.page != page_number:
                raise ValueError("plan page does not match URL")
            panel = find_panel(page, panel_id)
            if payload is not None and payload.seed is not None:
                panel.seed = payload.seed
                write_page(root, page)
            render_project(
                settings,
                name,
                page=page_number,
                panel=panel_id,
                force=True,
            )
            output = compose_project_page(
                projects_root=settings.paths.projects_root,
                name=name,
                page_number=page_number,
                font_path=settings.defaults.font_path,
            )
            return {
                "rendered": True,
                "page_image_url": _versioned_url(
                    output, f"/api/pages/{page_number:02d}/image"
                ),
            }
        finally:
            lock.release()

    @application.get("/api/pages/{page_number}/image")
    def composed_image(page_number: int) -> FileResponse:
        path = safe_project_image(settings.paths.projects_root, name, page_number)
        return FileResponse(path, media_type="image/png")

    @application.get("/api/pages/{page_number}/panels/{panel_id}/image")
    def panel_image(page_number: int, panel_id: str) -> FileResponse:
        path = safe_project_image(
            settings.paths.projects_root,
            name,
            page_number,
            panel_id=panel_id,
        )
        return FileResponse(path, media_type="image/png")

    return application
