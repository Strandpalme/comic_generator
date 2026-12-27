import contextlib
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

import comic.references as references_module
import comic.render as render_module
from comic.comfy_server import with_input_directory
from comic.config import ComfyNodes, NodeMapping, load_settings
from comic.paths import reference_image_path
from comic.prompts import load_characters
from comic.render import (
    build_panel_specs,
    is_up_to_date,
    render_project,
    write_meta,
)
from comic.schema import Page, Panel, Project
from comic.workflow import WorkflowValues, apply_workflow, load_workflow

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_CONFIG = REPO_ROOT / "config.example.toml"
EDIT_WORKFLOW = REPO_ROOT / "workflows" / "qwen_image_2_1_edit.json"
T2I_WORKFLOW = REPO_ROOT / "workflows" / "qwen_image_t2i.json"


def _settings(tmp_path: Path):
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8").replace(
        'projects_root = "projects"', f'projects_root = "{tmp_path.as_posix()}"'
    )
    config = tmp_path / "config.toml"
    config.write_text(data, encoding="utf-8")
    settings = load_settings(config)
    settings.comfy.workflow = str(T2I_WORKFLOW)
    return settings


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "demo"
    page_root = root / "pages" / "01"
    page_root.mkdir(parents=True)
    project = Project(
        title="M5", language="en", page_width=400, page_height=600, style="ink"
    )
    page = Page(
        page=1,
        layout="full_splash",
        panels=[
            Panel(
                id="p01",
                slot=0,
                scene="Mira in a room",
                shot="wide",
                characters=["mira"],
                seed=42,
            )
        ],
    )
    (root / "project.json").write_text(project.model_dump_json(), encoding="utf-8")
    (root / "characters.json").write_text(
        '[{"id": "mira", "description": "short black hair"}]\n', encoding="utf-8"
    )
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")
    return root


def _edit_nodes() -> ComfyNodes:
    return ComfyNodes(
        positive_prompt=NodeMapping(node="6", input="prompt"),
        negative_prompt=NodeMapping(node="6", input="negative_prompt"),
        seed=NodeMapping(node="3", input="seed"),
        width=NodeMapping(node="5", input="width"),
        height=NodeMapping(node="5", input="height"),
        filename_prefix=NodeMapping(node="9", input="filename_prefix"),
        reference_source=NodeMapping(node="10", input="image"),
        reference_images=NodeMapping(node="6", input="images"),
        reference_resolution=NodeMapping(node="6", input="resolution"),
    )


def test_edit_workflow_clones_reference_loaders() -> None:
    workflow = load_workflow(EDIT_WORKFLOW)
    values = WorkflowValues(
        positive_prompt="Mira in a room",
        negative_prompt="text",
        seed=42,
        width=256,
        height=256,
        filename_prefix="p01",
        reference_images=("mira.png", "bob.png"),
        reference_resolution=1024,
    )

    result = apply_workflow(workflow, _edit_nodes(), values)

    assert result["10"]["inputs"]["image"] == "mira.png"
    assert result["11"]["inputs"]["image"] == "bob.png"
    assert result["6"]["inputs"]["images.image_1"] == ["10", 0]
    assert result["6"]["inputs"]["images.image_2"] == ["11", 0]
    assert result["6"]["inputs"]["prompt"] == "Mira in a room"
    assert result["6"]["inputs"]["negative_prompt"] == "text"
    assert result["6"]["inputs"]["resolution"] == 1024
    assert result["3"]["inputs"]["latent_image"] == ["5", 0]
    assert result["5"]["inputs"]["width"] == 256
    assert result["5"]["inputs"]["height"] == 256


def test_edit_workflow_removes_stale_reference_inputs() -> None:
    workflow = load_workflow(EDIT_WORKFLOW)
    workflow["6"]["inputs"]["images.image_2"] = ["99", 0]
    workflow["6"]["inputs"]["images.image_3"] = ["99", 0]
    values = WorkflowValues(
        positive_prompt="Mira in a room",
        negative_prompt="text",
        seed=42,
        width=256,
        height=256,
        filename_prefix="p01",
        reference_images=("mira.png",),
        reference_resolution=1024,
    )

    result = apply_workflow(workflow, _edit_nodes(), values)

    reference_keys = {key for key in result["6"]["inputs"] if key.startswith("images.")}
    assert reference_keys == {"images.image_1"}
    assert result["6"]["inputs"]["images.image_1"] == ["10", 0]


def test_reference_specs_require_files_and_track_resume(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _settings(tmp_path)
    project = Project.model_validate_json((root / "project.json").read_text())
    page = Page.model_validate_json((root / "pages" / "01" / "plan.json").read_text())

    with pytest.raises(FileNotFoundError, match="comic references"):
        build_panel_specs(
            project,
            page,
            load_characters(root),
            root / "pages" / "01",
            references_enabled=True,
        )

    reference = reference_image_path(root, "mira")
    reference.parent.mkdir(parents=True)
    Image.new("RGB", (20, 20), "navy").save(reference)
    spec = build_panel_specs(
        project,
        page,
        load_characters(root),
        root / "pages" / "01",
        references_enabled=True,
    )[0]
    assert spec.reference_images == ("mira.png",)
    assert spec.reference_resolution == 512
    spec.image_path.parent.mkdir(parents=True, exist_ok=True)
    spec.image_path.write_bytes(b"panel")
    write_meta(spec.meta_path, spec, workflow_name=EDIT_WORKFLOW.name)
    assert is_up_to_date(spec)
    assert not is_up_to_date(replace(spec, reference_images=("other.png",)))

    Image.new("RGB", (20, 20), "red").save(reference)
    changed_spec = build_panel_specs(
        project,
        page,
        load_characters(root),
        root / "pages" / "01",
        references_enabled=True,
    )[0]
    assert changed_spec.reference_hashes != spec.reference_hashes
    assert not is_up_to_date(changed_spec)


def test_generate_references_uses_t2i_and_skips_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    settings = _settings(tmp_path)
    events = []

    @contextlib.contextmanager
    def fake_server(settings, log_file=None):
        events.append("server")
        yield "http://fake"

    def fake_render(client, workflow, nodes, spec, workflow_name):
        events.append((spec.panel_id, workflow_name))
        spec.image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (20, 20), "navy").save(spec.image_path)
        write_meta(spec.meta_path, spec, workflow_name=workflow_name)

    monkeypatch.setattr(references_module, "comfy_server", fake_server)
    monkeypatch.setattr(references_module, "render_panel", fake_render)

    outputs = references_module.generate_references(settings, "demo")
    assert outputs == [reference_image_path(root, "mira")]
    assert events == ["server", ("mira", T2I_WORKFLOW.name)]
    assert references_module.generate_references(settings, "demo") == outputs
    assert events == ["server", ("mira", T2I_WORKFLOW.name)]


def test_render_project_uses_reference_workflow_and_input_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    settings = _settings(tmp_path)
    settings.comfy.reference_workflow = str(EDIT_WORKFLOW)
    settings.comfy.reference_nodes = _edit_nodes()
    reference = reference_image_path(root, "mira")
    reference.parent.mkdir(parents=True)
    Image.new("RGB", (20, 20), "navy").save(reference)
    events = []

    @contextlib.contextmanager
    def fake_server(comfy_settings, log_file=None):
        events.append(("server", comfy_settings.extra_args))
        yield "http://fake"

    def fake_render(client, workflow, nodes, spec, workflow_name):
        events.append(("panel", workflow_name, nodes, spec.reference_images))

    monkeypatch.setattr(render_module, "comfy_server", fake_server)
    monkeypatch.setattr(render_module, "render_panel", fake_render)

    assert render_project(settings, "demo", page=1, force=True) == [("p01", True)]
    server_args = events[0][1]
    assert "--input-directory" in server_args
    assert str(reference.parent) in server_args
    panel_event = events[1]
    assert panel_event[1] == EDIT_WORKFLOW.name
    assert panel_event[2] is settings.comfy.reference_nodes
    assert panel_event[3] == ("mira.png",)


def test_input_directory_override_replaces_old_value(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.comfy.extra_args = ["--input-directory", "/old", "--lowvram"]

    updated = with_input_directory(settings.comfy, tmp_path / "references")

    assert "/old" not in updated.extra_args
    assert updated.extra_args[-2:] == [
        "--input-directory",
        str(tmp_path / "references"),
    ]


def test_input_directory_makes_relative_paths_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    settings = _settings(tmp_path)

    updated = with_input_directory(settings.comfy, Path("projects/demo/references"))

    assert updated.extra_args[-1] == str(
        (tmp_path / "projects/demo/references").resolve()
    )
