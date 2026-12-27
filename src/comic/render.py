"""Render panels through the ComfyUI HTTP API (phase 2).

Resolution geometry and spec building are pure functions so they can be
tested without a GPU. The HTTP client talks to a running ComfyUI server;
process management lives in comfy_server.py.
"""

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path
from typing import Any

import httpx

from comic.comfy_server import comfy_server
from comic.config import ComfyNodes, Settings
from comic.layouts import Rect, get_slot_rect
from comic.paths import logs_dir, page_dir, panel_image_path, panels_dir, project_dir
from comic.prompts import build_negative_prompt, build_panel_prompt, load_characters
from comic.schema import Character, Page, Project
from comic.workflow import WorkflowValues, apply_workflow, load_workflow

logger = logging.getLogger(__name__)

DEFAULT_RENDER_TIMEOUT = 900.0
DEFAULT_POLL_INTERVAL = 1.0


def panel_resolution(
    page_size: tuple[int, int],
    rect: Rect,
    *,
    max_pixels: int = 1_000_000,
    multiple: int = 16,
) -> tuple[int, int]:
    """Return (width, height) for one panel slot.

    The slot's pixel aspect ratio (from the page size and the relative
    rectangle) is preserved, the area is limited to roughly ``max_pixels``,
    and both dimensions are rounded to multiples of ``multiple``.
    """
    page_width, page_height = page_size
    if page_width <= 0 or page_height <= 0:
        raise ValueError("page dimensions must be positive")
    if max_pixels <= 0:
        raise ValueError("max_pixels must be positive")
    if multiple <= 0:
        raise ValueError("multiple must be positive")

    aspect = (rect.width * page_width) / (rect.height * page_height)
    height = sqrt(max_pixels / aspect)
    width = aspect * height

    def snap(value: float) -> int:
        return max(multiple, round(value / multiple) * multiple)

    return snap(width), snap(height)


@dataclass(frozen=True)
class PanelSpec:
    """Everything needed to render one panel, including output paths."""

    panel_id: str
    prompt: str
    negative_prompt: str | None
    seed: int
    width: int
    height: int
    image_path: Path
    meta_path: Path


def build_panel_specs(
    project: Project,
    page: Page,
    characters: dict[str, Character],
    page_root: str | Path,
    *,
    max_pixels: int = 1_000_000,
    multiple: int = 16,
    seed_override: int | None = None,
    panel_filter: str | None = None,
) -> list[PanelSpec]:
    """Build render specs for the panels of one page.

    Prompts are assembled by code from style, character descriptions,
    scene, shot, and mood. ``seed_override`` replaces every panel seed
    (single-panel re-rolls); ``panel_filter`` keeps one panel only.
    """
    page_root = Path(page_root)
    page_size = (project.page_width, project.page_height)
    specs: list[PanelSpec] = []
    for panel in page.panels:
        if panel_filter is not None and panel.id != panel_filter:
            continue
        rect = get_slot_rect(page.layout, panel.slot)
        width, height = panel_resolution(
            page_size, rect, max_pixels=max_pixels, multiple=multiple
        )
        specs.append(
            PanelSpec(
                panel_id=panel.id,
                prompt=build_panel_prompt(panel, characters, project.style),
                negative_prompt=build_negative_prompt(),
                seed=seed_override if seed_override is not None else panel.seed,
                width=width,
                height=height,
                image_path=panel_image_path(page_root, panel.id),
                meta_path=panels_dir(page_root) / f"{panel.id}.meta.json",
            )
        )
    if panel_filter is not None and not specs:
        raise ValueError(f"page has no panel {panel_filter!r}")
    return specs


def read_meta(meta_path: str | Path) -> dict[str, Any] | None:
    """Return the panel meta JSON, or None when missing or invalid."""
    try:
        data = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_meta(
    meta_path: str | Path,
    spec: PanelSpec,
    *,
    workflow_name: str,
) -> None:
    """Write the meta JSON next to a rendered panel image."""
    meta = {
        "prompt": spec.prompt,
        "negative_prompt": spec.negative_prompt,
        "seed": spec.seed,
        "width": spec.width,
        "height": spec.height,
        "workflow": workflow_name,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    Path(meta_path).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def is_up_to_date(spec: PanelSpec) -> bool:
    """True when the panel PNG exists and its meta matches prompt and seed."""
    if not spec.image_path.is_file():
        return False
    meta = read_meta(spec.meta_path)
    if meta is None:
        return False
    return (
        meta.get("prompt") == spec.prompt
        and meta.get("seed") == spec.seed
        and meta.get("width") == spec.width
        and meta.get("height") == spec.height
    )


class ComfyClient:
    """Thin client for the ComfyUI HTTP API (queue, poll, download)."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def queue_prompt(self, workflow: dict[str, Any]) -> str:
        """Submit a workflow and return its prompt id."""
        response = self._client.post("/prompt", json={"prompt": workflow})
        response.raise_for_status()
        data = response.json()
        return str(data["prompt_id"])

    def wait_for_result(
        self,
        prompt_id: str,
        *,
        timeout: float = DEFAULT_RENDER_TIMEOUT,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
    ) -> dict[str, Any]:
        """Poll the history endpoint until the prompt has an entry."""
        deadline = time.monotonic() + timeout
        while True:
            response = self._client.get(f"/history/{prompt_id}")
            response.raise_for_status()
            entry = response.json().get(prompt_id)
            if entry:
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    raise RuntimeError(
                        f"ComfyUI reported an execution error for {prompt_id}"
                    )
                return entry
            if time.monotonic() >= deadline:
                raise TimeoutError(f"prompt {prompt_id} did not finish in time")
            time.sleep(poll_interval)

    def download_image(self, image: dict[str, str]) -> bytes:
        """Download one image entry from the /view endpoint."""
        response = self._client.get(
            "/view",
            params={
                "filename": image["filename"],
                "subfolder": image.get("subfolder", ""),
                "type": image.get("type", "output"),
            },
        )
        response.raise_for_status()
        return response.content


def extract_image(entry: dict[str, Any]) -> dict[str, str]:
    """Return the first image entry of a history result."""
    outputs = entry.get("outputs") or {}
    for node_output in outputs.values():
        images = node_output.get("images") or []
        if images:
            return images[0]
    raise RuntimeError("ComfyUI result contains no images")


def render_panel(
    client: ComfyClient,
    workflow: dict[str, Any],
    nodes: ComfyNodes,
    spec: PanelSpec,
    *,
    workflow_name: str,
    timeout: float = DEFAULT_RENDER_TIMEOUT,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
) -> None:
    """Render one panel to disk and write its meta JSON.

    Callers decide whether to skip up-to-date panels (see render_project);
    this function always renders what it is given.
    """
    values = WorkflowValues(
        positive_prompt=spec.prompt,
        negative_prompt=spec.negative_prompt,
        seed=spec.seed,
        width=spec.width,
        height=spec.height,
        filename_prefix=spec.panel_id,
    )
    filled = apply_workflow(workflow, nodes, values)
    prompt_id = client.queue_prompt(filled)
    entry = client.wait_for_result(
        prompt_id, timeout=timeout, poll_interval=poll_interval
    )
    image = extract_image(entry)
    spec.image_path.parent.mkdir(parents=True, exist_ok=True)
    spec.image_path.write_bytes(client.download_image(image))
    write_meta(spec.meta_path, spec, workflow_name=workflow_name)
    logger.info("panel %s rendered to %s", spec.panel_id, spec.image_path)


def selected_page_roots(project_root: str | Path, page: int | None) -> list[Path]:
    """Return page directories with a plan.json, one page or all planned ones."""
    project_root = Path(project_root)
    if page is not None:
        page_root = page_dir(project_root, page)
        if not (page_root / "plan.json").is_file():
            raise FileNotFoundError(f"page {page:02d} has no plan.json")
        return [page_root]
    pages_root = project_root / "pages"
    if not pages_root.is_dir():
        return []
    return sorted(
        path
        for path in pages_root.iterdir()
        if path.is_dir() and (path / "plan.json").is_file()
    )


def render_project(
    settings: Settings,
    name: str,
    *,
    page: int | None = None,
    panel: str | None = None,
    seed: int | None = None,
    force: bool = False,
    page_numbers: list[int] | None = None,
) -> list[tuple[str, bool]]:
    """Render requested panels, starting ComfyUI only when work is pending.

    Returns one (panel_id, rendered) pair per panel in plan order; rendered is
    False when the panel was skipped because it is already up to date.
    ``page_numbers`` selects an explicit list of pages for build orchestration.
    """
    project_root = project_dir(settings.paths.projects_root, name)
    if not project_root.is_dir():
        raise FileNotFoundError(f"project not found: {project_root}")
    project = Project.model_validate_json(
        (project_root / "project.json").read_text(encoding="utf-8")
    )
    characters = load_characters(project_root)

    if page is not None and page_numbers is not None:
        raise ValueError("page and page_numbers are mutually exclusive")
    if page_numbers is not None:
        if not page_numbers:
            raise ValueError("page_numbers must not be empty")
        page_roots = [page_dir(project_root, number) for number in page_numbers]
        for page_root in page_roots:
            if not (page_root / "plan.json").is_file():
                raise FileNotFoundError(f"page {page_root.name} has no plan.json")
    else:
        page_roots = selected_page_roots(project_root, page)
    if not page_roots:
        raise FileNotFoundError("no planned pages; run the plan phase first")

    specs: list[PanelSpec] = []
    for page_root in page_roots:
        page_plan = Page.model_validate_json(
            (page_root / "plan.json").read_text(encoding="utf-8")
        )
        specs.extend(
            build_panel_specs(
                project,
                page_plan,
                characters,
                page_root,
                max_pixels=settings.defaults.render_max_pixels,
                multiple=settings.defaults.render_multiple,
                seed_override=seed,
                panel_filter=panel,
            )
        )

    rendered = [False] * len(specs)
    pending = [
        index for index, spec in enumerate(specs) if force or not is_up_to_date(spec)
    ]
    if not pending:
        return [(spec.panel_id, False) for spec in specs]

    workflow_path = Path(settings.comfy.workflow)
    if not workflow_path.is_file():
        raise FileNotFoundError(f"workflow file not found: {workflow_path}")
    workflow = load_workflow(workflow_path)
    log_file = logs_dir(project_root) / "comfy.log"
    with (
        comfy_server(settings.comfy, log_file=log_file) as base_url,
        httpx.Client(base_url=base_url, timeout=60.0) as http_client,
    ):
        client = ComfyClient(http_client)
        for index in pending:
            spec = specs[index]
            render_panel(
                client,
                workflow,
                settings.comfy.nodes,
                spec,
                workflow_name=workflow_path.name,
            )
            rendered[index] = True
    return [(spec.panel_id, rendered[index]) for index, spec in enumerate(specs)]
