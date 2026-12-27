"""Generate and manage project-local character reference images (M5)."""

from dataclasses import replace
from pathlib import Path

import httpx

from comic.comfy_server import comfy_server
from comic.config import Settings
from comic.layouts import Rect
from comic.paths import (
    ensure_path_within,
    logs_dir,
    project_dir,
    reference_image_path,
    references_dir,
)
from comic.planner import panel_seed
from comic.prompts import build_negative_prompt, build_panel_prompt, load_characters
from comic.render import (
    ComfyClient,
    PanelSpec,
    is_up_to_date,
    panel_resolution,
    render_panel,
)
from comic.schema import Character, Panel, Project
from comic.workflow import load_workflow, workflow_digest


def reference_spec(
    settings: Settings,
    project: Project,
    character: Character,
    project_root: Path,
    project_name: str,
) -> PanelSpec:
    """Build one deterministic character-sheet render specification."""
    seed = panel_seed(project_name, 0, character.id)
    panel = Panel(
        id=character.id,
        slot=0,
        scene=f"{character.description}, character reference sheet",
        shot="full body",
        mood="neutral",
        seed=seed,
    )
    width, height = panel_resolution(
        (project.page_width, project.page_height),
        Rect(0, 0, 1, 1),
        max_pixels=settings.defaults.render_max_pixels,
        multiple=settings.defaults.render_multiple,
    )
    image_path = ensure_path_within(
        project_root, reference_image_path(project_root, character.id)
    )
    meta_path = ensure_path_within(project_root, image_path.with_suffix(".meta.json"))
    return PanelSpec(
        panel_id=character.id,
        prompt=build_panel_prompt(panel, {}, project.style),
        negative_prompt=build_negative_prompt(),
        seed=seed,
        width=width,
        height=height,
        image_path=image_path,
        meta_path=meta_path,
    )


def generate_references(
    settings: Settings, name: str, *, force: bool = False
) -> list[Path]:
    """Generate missing character sheets with the configured T2I workflow."""
    project_root = project_dir(settings.paths.projects_root, name)
    if not project_root.is_dir():
        raise FileNotFoundError(f"project not found: {project_root}")
    project = Project.model_validate_json(
        (project_root / "project.json").read_text(encoding="utf-8")
    )
    characters = load_characters(project_root)
    if not characters:
        return []
    reference_root = ensure_path_within(project_root, references_dir(project_root))
    reference_root.mkdir(parents=True, exist_ok=True)
    specs = [
        reference_spec(settings, project, character, project_root, name)
        for character in characters.values()
    ]

    workflow_path = Path(settings.comfy.workflow)
    workflow = load_workflow(workflow_path) if workflow_path.is_file() else None
    if workflow is not None:
        digest = workflow_digest(workflow)
        specs = [replace(spec, workflow_hash=digest) for spec in specs]
    workflow_name = workflow_path.name if workflow is not None else None
    pending = [
        spec
        for spec in specs
        if force or not is_up_to_date(spec, workflow_name=workflow_name)
    ]
    if not pending:
        return [spec.image_path for spec in specs]
    if workflow is None:
        raise FileNotFoundError(f"workflow file not found: {workflow_path}")

    log_file = logs_dir(project_root) / "comfy.log"
    with (
        comfy_server(settings.comfy, log_file=log_file) as base_url,
        httpx.Client(base_url=base_url, timeout=60.0) as http_client,
    ):
        client = ComfyClient(http_client)
        for spec in pending:
            render_panel(
                client,
                workflow,
                settings.comfy.nodes,
                spec,
                workflow_name=workflow_path.name,
            )
    return [spec.image_path for spec in specs]
