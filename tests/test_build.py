import contextlib
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

import comic.build as build_module
import comic.render as render_module
from comic.build import build_page_numbers, build_project
from comic.cli import app
from comic.config import Settings, load_settings
from comic.init import init_project
from comic.paths import page_dir
from comic.render import build_panel_specs, render_project, write_meta
from comic.schema import Page, Panel, Project

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _settings(tmp_path: Path) -> Settings:
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    data = data.replace(
        'projects_root = "projects"', f'projects_root = "{tmp_path.as_posix()}"'
    )
    config_path = tmp_path / "config.toml"
    config_path.write_text(data, encoding="utf-8")
    return load_settings(config_path)


def _page(number: int) -> Page:
    return Page(
        page=number,
        layout="full_splash",
        panels=[
            Panel(
                id=f"p{number:02d}",
                slot=0,
                scene="A quiet room",
                shot="wide",
                seed=42,
            )
        ],
    )


def _project(tmp_path: Path, page_numbers: tuple[int, ...] = ()) -> Path:
    root = init_project(
        tmp_path,
        "demo",
        title="Demo",
        language="de",
        page_width=400,
        page_height=600,
    )
    for number in page_numbers:
        page_root = page_dir(root, number)
        page_root.mkdir(parents=True, exist_ok=True)
        (page_root / "plan.json").write_text(
            _page(number).model_dump_json(), encoding="utf-8"
        )
    return root


def _install_build_fakes(monkeypatch: pytest.MonkeyPatch, events: list) -> None:
    def fake_plan(settings: Settings, name: str, **kwargs: object) -> Path:
        number = int(kwargs["page"])
        events.append(("plan", number))
        page_root = page_dir(Path(settings.paths.projects_root) / name, number)
        page_root.mkdir(parents=True, exist_ok=True)
        (page_root / "plan.json").write_text(
            _page(number).model_dump_json(), encoding="utf-8"
        )
        return page_root / "plan.json"

    def fake_render(settings: Settings, name: str, **kwargs: object) -> list:
        events.append(("render", kwargs["page_numbers"], kwargs["force"]))
        return []

    def fake_compose(**kwargs: object) -> Path:
        number = int(kwargs["page_number"])
        events.append(("compose", number))
        root = Path(kwargs["projects_root"]) / str(kwargs["name"])
        return page_dir(root, number) / "page.png"

    monkeypatch.setattr(build_module, "plan_project", fake_plan)
    monkeypatch.setattr(build_module, "render_project", fake_render)
    monkeypatch.setattr(build_module, "compose_project_page", fake_compose)


def test_build_page_numbers_selects_requested_pages(tmp_path: Path) -> None:
    root = _project(tmp_path, (1, 3))

    assert build_page_numbers(root) == [1, 3]
    assert build_page_numbers(root, pages=2) == [2, 3]
    assert build_page_numbers(root, page=4) == [4]
    with pytest.raises(ValueError, match="mutually exclusive"):
        build_page_numbers(root, page=1, pages=2)
    with pytest.raises(ValueError, match="positive"):
        build_page_numbers(root, pages=0)


def test_build_project_plans_renders_then_composes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    settings = _settings(tmp_path)
    events: list = []
    _install_build_fakes(monkeypatch, events)

    outputs = build_project(settings, "demo", pages=2)

    assert events == [
        ("plan", 1),
        ("plan", 2),
        ("render", [1, 2], False),
        ("compose", 1),
        ("compose", 2),
    ]
    assert outputs == [
        tmp_path / "demo" / "pages" / "01" / "page.png",
        tmp_path / "demo" / "pages" / "02" / "page.png",
    ]


def test_build_project_reuses_plans_and_force_only_renders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, (1, 2))
    settings = _settings(tmp_path)
    events: list = []
    _install_build_fakes(monkeypatch, events)

    build_project(settings, "demo", force=True)

    assert events == [
        ("render", [1, 2], True),
        ("compose", 1),
        ("compose", 2),
    ]


def test_build_command_calls_build_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(tmp_path)
    expected = tmp_path / "demo" / "pages" / "01" / "page.png"

    def fake_build(
        settings: Settings,
        name: str,
        *,
        page: int | None = None,
        pages: int | None = None,
        force: bool = False,
    ) -> list[Path]:
        assert name == "demo"
        assert page is None
        assert pages == 2
        assert force is True
        return [expected]

    monkeypatch.setattr("comic.cli.build_project", fake_build)
    result = CliRunner().invoke(
        app,
        [
            "build",
            "demo",
            "--pages",
            "2",
            "--force",
            "--config",
            str(tmp_path / "config.toml"),
        ],
    )

    assert result.exit_code == 0, result.output
    assert f"Built page: {expected}" in result.output


def test_render_project_skips_server_when_panels_are_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path, (1,))
    settings = _settings(tmp_path)
    settings.comfy.workflow = str(tmp_path / "missing-workflow.json")
    project = Project.model_validate_json(
        (root / "project.json").read_text(encoding="utf-8")
    )
    page = Page.model_validate_json(
        (root / "pages" / "01" / "plan.json").read_text(encoding="utf-8")
    )
    spec = build_panel_specs(project, page, {}, root / "pages" / "01")[0]
    spec.image_path.parent.mkdir(parents=True, exist_ok=True)
    spec.image_path.write_bytes(b"current image")
    write_meta(spec.meta_path, spec, workflow_name="wf.json")

    def fail_server(*args: object, **kwargs: object) -> None:
        raise AssertionError("ComfyUI must not start for current panels")

    monkeypatch.setattr(render_module, "comfy_server", fail_server)

    assert render_project(settings, "demo", page_numbers=[1]) == [("p01", False)]


def test_render_project_explicit_pages_use_one_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, (1, 2))
    settings = _settings(tmp_path)
    settings.comfy.workflow = str(REPO_ROOT / "workflows" / "qwen_image_t2i.json")
    events: list = []

    @contextlib.contextmanager
    def fake_server(settings: object, log_file: Path | None = None):
        events.append("server")
        yield "http://fake"

    def fake_render(
        client: object,
        workflow: object,
        nodes: object,
        spec: object,
        workflow_name: str,
    ) -> None:
        events.append(("panel", spec.panel_id))

    monkeypatch.setattr(render_module, "comfy_server", fake_server)
    monkeypatch.setattr(render_module, "render_panel", fake_render)

    assert render_project(settings, "demo", page_numbers=[1, 2]) == [
        ("p01", True),
        ("p02", True),
    ]
    assert events == ["server", ("panel", "p01"), ("panel", "p02")]


def test_build_project_writes_composed_page_without_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    settings = _settings(tmp_path)
    settings.comfy.workflow = str(REPO_ROOT / "workflows" / "qwen_image_t2i.json")

    def fake_plan(settings: Settings, name: str, **kwargs: object) -> Path:
        number = int(kwargs["page"])
        page_root = page_dir(Path(settings.paths.projects_root) / name, number)
        page_root.mkdir(parents=True, exist_ok=True)
        (page_root / "plan.json").write_text(
            _page(number).model_dump_json(), encoding="utf-8"
        )
        return page_root / "plan.json"

    @contextlib.contextmanager
    def fake_server(settings: object, log_file: Path | None = None):
        yield "http://fake"

    def fake_render_panel(
        client: object,
        workflow: object,
        nodes: object,
        spec: object,
        workflow_name: str,
    ) -> None:
        spec.image_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (spec.width, spec.height), "white").save(spec.image_path)
        write_meta(spec.meta_path, spec, workflow_name=workflow_name)

    monkeypatch.setattr(build_module, "plan_project", fake_plan)
    monkeypatch.setattr(render_module, "comfy_server", fake_server)
    monkeypatch.setattr(render_module, "render_panel", fake_render_panel)

    outputs = build_project(settings, "demo", page=1)

    assert outputs == [root / "pages" / "01" / "page.png"]
    assert (root / "pages" / "01" / "panels" / "p01.png").is_file()
    assert (root / "pages" / "01" / "panels" / "p01.meta.json").is_file()
    with Image.open(outputs[0]) as image:
        assert image.size == (400, 600)
