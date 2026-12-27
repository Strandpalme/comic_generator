import io
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from comic.cli import app
from comic.config import ComfyNodes, NodeMapping
from comic.layouts import get_slot_rect
from comic.render import (
    ComfyClient,
    PanelSpec,
    build_panel_specs,
    extract_image,
    is_up_to_date,
    panel_resolution,
    read_meta,
    render_panel,
    selected_page_roots,
    write_meta,
)
from comic.schema import Character, Page, Panel, Project

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"

PAGE = (1800, 2700)


def test_full_splash_is_about_one_megapixel() -> None:
    rect = get_slot_rect("full_splash", 0)

    width, height = panel_resolution(PAGE, rect)

    assert width % 16 == 0
    assert height % 16 == 0
    assert 900_000 <= width * height <= 1_100_000


def test_aspect_ratio_is_preserved() -> None:
    rect = get_slot_rect("grid_2x2", 0)
    expected_aspect = (rect.width * PAGE[0]) / (rect.height * PAGE[1])

    width, height = panel_resolution(PAGE, rect)

    assert abs(width / height - expected_aspect) < 0.02


def test_slot_resolution_depends_on_page_size() -> None:
    rect = get_slot_rect("two_rows", 0)
    wide, _ = panel_resolution((2700, 1800), rect)
    tall, _ = panel_resolution((1800, 2700), rect)

    assert wide > tall


def test_custom_limits() -> None:
    rect = get_slot_rect("full_splash", 0)

    width, height = panel_resolution(PAGE, rect, max_pixels=250_000, multiple=8)

    assert width % 8 == 0 and height % 8 == 0
    assert width * height < 300_000


def test_minimum_size_is_one_multiple() -> None:
    rect = get_slot_rect("grid_2x2", 0)

    width, height = panel_resolution((16, 16), rect, max_pixels=1)

    assert (width, height) == (16, 16)


@pytest.mark.parametrize(
    ("page_size", "kwargs"),
    [
        ((0, 100), {}),
        ((100, -1), {}),
        ((100, 100), {"max_pixels": 0}),
        ((100, 100), {"multiple": 0}),
    ],
)
def test_invalid_arguments_raise(page_size: tuple[int, int], kwargs: dict) -> None:
    rect = get_slot_rect("full_splash", 0)
    with pytest.raises(ValueError):
        panel_resolution(page_size, rect, **kwargs)


# --- panel specs -----------------------------------------------------------


def _project_page() -> tuple[Project, Page, dict[str, Character]]:
    project = Project(
        title="Demo", language="de", page_width=1800, page_height=2700, style="ink"
    )
    page = Page(
        page=1,
        layout="grid_2x2",
        panels=[
            Panel(
                id="p01",
                slot=0,
                scene="a quiet room",
                shot="wide",
                characters=["mira"],
                seed=42,
            ),
            Panel(id="p02", slot=1, scene="the hallway", shot="close", seed=7),
        ],
    )
    characters = {"mira": Character(id="mira", description="short black hair")}
    return project, page, characters


def test_build_panel_specs(tmp_path: Path) -> None:
    project, page, characters = _project_page()

    specs = build_panel_specs(project, page, characters, tmp_path)

    assert [spec.panel_id for spec in specs] == ["p01", "p02"]
    first = specs[0]
    assert "short black hair" in first.prompt
    assert "a quiet room" in first.prompt
    assert "ink" in first.prompt
    assert first.seed == 42
    assert first.width % 16 == 0 and first.height % 16 == 0
    assert first.image_path == tmp_path / "panels" / "p01.png"
    assert first.meta_path == tmp_path / "panels" / "p01.meta.json"
    assert first.negative_prompt is not None and "text" in first.negative_prompt


def test_build_panel_specs_seed_override_and_filter(tmp_path: Path) -> None:
    project, page, characters = _project_page()

    specs = build_panel_specs(
        project, page, characters, tmp_path, seed_override=9, panel_filter="p02"
    )

    assert len(specs) == 1
    assert specs[0].panel_id == "p02"
    assert specs[0].seed == 9


def test_build_panel_specs_unknown_filter_raises(tmp_path: Path) -> None:
    project, page, characters = _project_page()

    with pytest.raises(ValueError, match="no panel 'ghost'"):
        build_panel_specs(project, page, characters, tmp_path, panel_filter="ghost")


# --- meta and resume -------------------------------------------------------


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "gray").save(buffer, format="PNG")
    return buffer.getvalue()


def _spec(tmp_path: Path) -> PanelSpec:
    return PanelSpec(
        panel_id="p01",
        prompt="a quiet room",
        negative_prompt="text",
        seed=42,
        width=816,
        height=1232,
        image_path=tmp_path / "panels" / "p01.png",
        meta_path=tmp_path / "panels" / "p01.meta.json",
    )


def test_meta_round_trip_and_up_to_date(tmp_path: Path) -> None:
    spec = _spec(tmp_path)

    assert not is_up_to_date(spec)
    spec.image_path.parent.mkdir(parents=True)
    spec.image_path.write_bytes(_png_bytes())
    write_meta(spec.meta_path, spec, workflow_name="wf.json")

    assert is_up_to_date(spec)
    meta = read_meta(spec.meta_path)
    assert meta is not None
    assert meta["prompt"] == "a quiet room"
    assert meta["seed"] == 42
    assert meta["workflow"] == "wf.json"
    assert "timestamp" in meta


def test_up_to_date_false_on_seed_mismatch(tmp_path: Path) -> None:
    spec = _spec(tmp_path)
    spec.image_path.parent.mkdir(parents=True)
    spec.image_path.write_bytes(_png_bytes())
    write_meta(spec.meta_path, spec, workflow_name="wf.json")

    changed = PanelSpec(
        panel_id=spec.panel_id,
        prompt=spec.prompt,
        negative_prompt=spec.negative_prompt,
        seed=43,
        width=spec.width,
        height=spec.height,
        image_path=spec.image_path,
        meta_path=spec.meta_path,
    )
    assert not is_up_to_date(changed)


def test_up_to_date_checks_negative_prompt_and_workflow(tmp_path: Path) -> None:
    spec = _spec(tmp_path)
    spec.image_path.parent.mkdir(parents=True)
    spec.image_path.write_bytes(_png_bytes())
    write_meta(spec.meta_path, spec, workflow_name="wf.json")

    assert not is_up_to_date(replace(spec, negative_prompt="different"))
    assert not is_up_to_date(spec, workflow_name="other.json")

    hashed = replace(spec, workflow_hash="workflow-a")
    write_meta(spec.meta_path, hashed, workflow_name="wf.json")
    assert is_up_to_date(hashed, workflow_name="wf.json")
    assert not is_up_to_date(replace(hashed, workflow_hash="workflow-b"))


def test_up_to_date_false_on_invalid_meta(tmp_path: Path) -> None:
    spec = _spec(tmp_path)
    spec.image_path.parent.mkdir(parents=True)
    spec.image_path.write_bytes(_png_bytes())
    spec.meta_path.write_text("{broken", encoding="utf-8")

    assert not is_up_to_date(spec)
    assert read_meta(spec.meta_path) is None


# --- ComfyClient against a mock transport ----------------------------------


def _mock_client(handler: Any) -> ComfyClient:
    return ComfyClient(
        httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")
    )


def test_comfy_client_queue_poll_download() -> None:
    calls = {"history": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "abc"})
        if request.url.path == "/history/abc":
            calls["history"] += 1
            if calls["history"] == 1:
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    "abc": {
                        "status": {"status_str": "success"},
                        "outputs": {
                            "9": {
                                "images": [
                                    {
                                        "filename": "p01_00001.png",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                },
            )
        if request.url.path == "/view":
            return httpx.Response(200, content=_png_bytes())
        return httpx.Response(404)

    client = _mock_client(handler)

    prompt_id = client.queue_prompt({"6": {"inputs": {"text": "x"}}})
    assert prompt_id == "abc"
    entry = client.wait_for_result(prompt_id, poll_interval=0.0)
    image = extract_image(entry)
    assert client.download_image(image) == _png_bytes()
    assert calls["history"] == 2


def test_comfy_client_raises_on_execution_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"abc": {"status": {"status_str": "error"}, "outputs": {}}},
        )

    client = _mock_client(handler)

    with pytest.raises(RuntimeError, match="execution error"):
        client.wait_for_result("abc", poll_interval=0.0)


def test_comfy_client_times_out() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _mock_client(handler)

    with pytest.raises(TimeoutError):
        client.wait_for_result("abc", timeout=0.05, poll_interval=0.01)


def test_extract_image_without_images_raises() -> None:
    with pytest.raises(RuntimeError, match="no images"):
        extract_image({"outputs": {"9": {"images": []}}})


# --- render_panel with a fake client ---------------------------------------


class FakeClient:
    def __init__(self) -> None:
        self.queued: list[dict[str, Any]] = []

    def queue_prompt(self, workflow: dict[str, Any]) -> str:
        self.queued.append(workflow)
        return "prompt-1"

    def wait_for_result(self, prompt_id: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "status": {"status_str": "success"},
            "outputs": {
                "9": {
                    "images": [
                        {"filename": "p01_00001.png", "subfolder": "", "type": "output"}
                    ]
                }
            },
        }

    def download_image(self, image: dict[str, str]) -> bytes:
        return _png_bytes()


WORKFLOW: dict[str, Any] = {
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "placeholder"}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "placeholder neg"}},
    "3": {"class_type": "KSampler", "inputs": {"seed": 0}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512}},
    "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyUI"}},
}

NODES = ComfyNodes(
    positive_prompt=NodeMapping(node="6", input="text"),
    negative_prompt=NodeMapping(node="7", input="text"),
    seed=NodeMapping(node="3", input="seed"),
    width=NodeMapping(node="5", input="width"),
    height=NodeMapping(node="5", input="height"),
    filename_prefix=NodeMapping(node="9", input="filename_prefix"),
)


def test_render_panel_writes_image_and_meta(tmp_path: Path) -> None:
    spec = _spec(tmp_path)
    client = FakeClient()

    render_panel(client, WORKFLOW, NODES, spec, workflow_name="wf.json")

    assert spec.image_path.read_bytes() == _png_bytes()
    assert is_up_to_date(spec)
    queued = client.queued[0]
    assert queued["6"]["inputs"]["text"] == "a quiet room"
    assert queued["3"]["inputs"]["seed"] == 42
    assert queued["5"]["inputs"]["width"] == 816
    assert queued["9"]["inputs"]["filename_prefix"] == "p01"


def test_selected_page_roots(tmp_path: Path) -> None:
    (tmp_path / "pages" / "01").mkdir(parents=True)
    (tmp_path / "pages" / "01" / "plan.json").write_text("{}", encoding="utf-8")
    (tmp_path / "pages" / "02").mkdir()

    assert selected_page_roots(tmp_path, None) == [tmp_path / "pages" / "01"]
    assert selected_page_roots(tmp_path, 1) == [tmp_path / "pages" / "01"]

    with pytest.raises(FileNotFoundError):
        selected_page_roots(tmp_path, 2)


def test_selected_page_roots_use_numeric_order(tmp_path: Path) -> None:
    for name in ("100", "2", "10", "not-a-page"):
        page_root = tmp_path / "pages" / name
        page_root.mkdir(parents=True)
        (page_root / "plan.json").write_text("{}", encoding="utf-8")

    assert [path.name for path in selected_page_roots(tmp_path, None)] == [
        "2",
        "10",
        "100",
    ]


# --- CLI dry run -----------------------------------------------------------


def _config_path(tmp_path: Path) -> Path:
    config_data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    config_data = config_data.replace(
        'projects_root = "projects"',
        f'projects_root = "{(tmp_path / "projects").as_posix()}"',
    )
    config_path = tmp_path / "config.toml"
    config_path.write_text(config_data, encoding="utf-8")
    return config_path


def test_render_dry_run_lists_panels(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()
    runner.invoke(app, ["init", "demo", "--config", str(config_path)])
    page_root = tmp_path / "projects" / "demo" / "pages" / "01"
    page_root.mkdir(parents=True)
    project, page, _ = _project_page()
    (tmp_path / "projects" / "demo" / "project.json").write_text(
        project.model_dump_json(), encoding="utf-8"
    )
    (tmp_path / "projects" / "demo" / "characters.json").write_text(
        json.dumps([{"id": "mira", "description": "short black hair"}]),
        encoding="utf-8",
    )
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")

    result = runner.invoke(
        app, ["render", "demo", "--dry-run", "--config", str(config_path)]
    )

    assert result.exit_code == 0, result.output
    assert "p01" in result.output and "p02" in result.output
    assert "seed=42" in result.output
    assert "will render" in result.output


def test_render_dry_run_panel_filter(tmp_path: Path) -> None:
    config_path = _config_path(tmp_path)
    runner = CliRunner()
    runner.invoke(app, ["init", "demo", "--config", str(config_path)])
    page_root = tmp_path / "projects" / "demo" / "pages" / "01"
    page_root.mkdir(parents=True)
    project, page, _ = _project_page()
    (tmp_path / "projects" / "demo" / "project.json").write_text(
        project.model_dump_json(), encoding="utf-8"
    )
    (tmp_path / "projects" / "demo" / "characters.json").write_text(
        "[]", encoding="utf-8"
    )
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")

    result = runner.invoke(
        app,
        ["render", "demo", "--dry-run", "--panel", "p02", "--config", str(config_path)],
    )

    assert result.exit_code == 0, result.output
    assert "p02" in result.output
    assert "p01 " not in result.output
