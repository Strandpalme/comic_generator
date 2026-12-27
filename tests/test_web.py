import base64
import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from typer.testing import CliRunner

from comic.cli import app as cli_app
from comic.config import load_settings
from comic.schema import Bubble, BubbleType, Page, Panel, Project
from comic.web.app import create_app
from comic.web.editor import safe_project_image
from comic.web.server import is_loopback_host, validate_web_settings

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def _settings(tmp_path: Path, *, host: str = "127.0.0.1", token: str = ""):
    projects_root = tmp_path / "projects"
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    data = data.replace(
        'projects_root = "projects"', f'projects_root = "{projects_root.as_posix()}"'
    )
    data = data.replace('host = "127.0.0.1"', f'host = "{host}"')
    data = data.replace('token = ""', f'token = "{token}"')
    path = tmp_path / "config.toml"
    path.write_text(data, encoding="utf-8")
    return load_settings(path)


def _write_project(tmp_path: Path) -> Path:
    root = tmp_path / "projects" / "demo"
    page_root = root / "pages" / "01"
    panels_root = page_root / "panels"
    panels_root.mkdir(parents=True)
    project = Project(
        title="Web test",
        language="en",
        page_width=400,
        page_height=600,
        style="clean lines",
    )
    page = Page(
        page=1,
        layout="two_rows",
        panels=[
            Panel(
                id="p01",
                slot=0,
                scene="A quiet room",
                shot="wide",
                mood="calm",
                seed=42,
                bubbles=[
                    Bubble(
                        type=BubbleType.CAPTION,
                        text="Hello",
                        x=0.2,
                        y=0.3,
                    )
                ],
            ),
            Panel(
                id="p02",
                slot=1,
                scene="A blue sky",
                shot="close",
                seed=43,
            ),
        ],
    )
    (root / "project.json").write_text(project.model_dump_json(), encoding="utf-8")
    (root / "characters.json").write_text("[]\n", encoding="utf-8")
    (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")
    for panel_id in ("p01", "p02"):
        Image.new("RGB", (32, 32), "navy").save(panels_root / f"{panel_id}.png")
    return root


@pytest.fixture
def env(tmp_path: Path):
    root = _write_project(tmp_path)
    settings = _settings(tmp_path)
    application = create_app(settings, "demo")
    with TestClient(application) as client:
        yield client, settings, root, application


def test_state_page_and_static_files(env) -> None:
    client, _, _, _ = env

    state = client.get("/api/state")
    assert state.status_code == 200
    assert state.json()["title"] == "Web test"
    assert state.json()["pages"][0]["panels_total"] == 2

    page = client.get("/api/pages/1")
    assert page.status_code == 200
    payload = page.json()
    assert payload["page"]["layout"] == "two_rows"
    assert payload["panels"][0]["rendered"] is True
    assert "A quiet room" in payload["panels"][0]["prompt"]
    assert payload["panels"][0]["image_url"].startswith("/api/pages/01/")
    assert payload["layouts"][0]["slots"]

    assert client.get("/").status_code == 200
    assert b"page-svg" in client.get("/").content
    assert client.get("/static/app.js").status_code == 200


def test_put_page_writes_valid_json_and_rejects_bad_slots(env) -> None:
    client, _, root, _ = env
    page = client.get("/api/pages/1").json()["page"]
    page["panels"][0]["scene"] = "A changed room"
    page["panels"][0]["bubbles"][0]["x"] = 0.4

    response = client.put("/api/pages/1", json=page)
    assert response.status_code == 200
    saved = Page.model_validate_json(
        (root / "pages" / "01" / "plan.json").read_text(encoding="utf-8")
    )
    assert saved.panels[0].scene == "A changed room"
    assert saved.panels[0].bubbles[0].x == 0.4

    invalid = copy.deepcopy(page)
    invalid["panels"][0]["slot"] = 99
    response = client.put("/api/pages/1", json=invalid)
    assert response.status_code == 400
    assert (
        Page.model_validate_json(
            (root / "pages" / "01" / "plan.json").read_text(encoding="utf-8")
        )
        .panels[0]
        .slot
        == 0
    )


def test_compose_and_png_routes(env) -> None:
    client, _, root, _ = env

    panel = client.get("/api/pages/01/panels/p01/image")
    assert panel.status_code == 200
    assert panel.headers["content-type"].startswith("image/png")

    composed = client.post("/api/pages/1/compose")
    assert composed.status_code == 200
    assert (root / "pages" / "01" / "page.png").is_file()
    assert client.get("/api/pages/01/image").status_code == 200


def test_render_uses_cli_render_and_compose_functions(
    env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, root, _ = env
    calls = {}

    def fake_render(settings, name, **kwargs):
        calls["render"] = (name, kwargs)
        return [("p01", True)]

    def fake_compose(*, projects_root, name, page_number, font_path):
        calls["compose"] = (name, page_number)
        output = root / "pages" / f"{page_number:02d}" / "page.png"
        Image.new("RGB", (40, 60), "white").save(output)
        return output

    monkeypatch.setattr("comic.web.app.render_project", fake_render)
    monkeypatch.setattr("comic.web.app.compose_project_page", fake_compose)

    response = client.post("/api/pages/1/panels/p01/render", json={"seed": 99})
    assert response.status_code == 200
    assert calls["render"][0] == "demo"
    assert calls["render"][1]["page"] == 1
    assert calls["render"][1]["panel"] == "p01"
    assert calls["render"][1]["force"] is True
    assert calls["compose"] == ("demo", 1)
    saved = Page.model_validate_json(
        (root / "pages" / "01" / "plan.json").read_text(encoding="utf-8")
    )
    assert saved.panels[0].seed == 99


def test_render_lock_returns_conflict(env) -> None:
    client, _, _, application = env
    assert application.state.render_lock.acquire(blocking=False)
    try:
        response = client.post("/api/pages/1/panels/p01/render", json={})
        assert response.status_code == 409
    finally:
        application.state.render_lock.release()


def test_token_protects_every_route(tmp_path: Path) -> None:
    _write_project(tmp_path)
    settings = _settings(tmp_path, token="secret")
    with TestClient(create_app(settings, "demo")) as client:
        assert client.get("/api/state").status_code == 401
        assert client.get("/").status_code == 401
        assert (
            client.get("/api/state", headers={"X-Comic-Token": "wrong"}).status_code
            == 401
        )
        assert (
            client.get("/api/state", headers={"X-Comic-Token": "secret"}).status_code
            == 200
        )
        basic = base64.b64encode(b"comic:secret").decode("ascii")
        assert (
            client.get(
                "/api/state", headers={"Authorization": f"Basic {basic}"}
            ).status_code
            == 200
        )


def test_non_loopback_requires_token(tmp_path: Path, capsys) -> None:
    _write_project(tmp_path)
    settings = _settings(tmp_path, host="0.0.0.0")
    with pytest.raises(ValueError, match="web.token"):
        validate_web_settings(settings)

    settings.web.token = "secret"
    validate_web_settings(settings)
    assert "WARNING" in capsys.readouterr().err
    assert is_loopback_host("127.0.0.1")
    assert is_loopback_host("::1")
    assert not is_loopback_host("0.0.0.0")


def test_image_symlink_cannot_escape_projects(tmp_path: Path) -> None:
    root = _write_project(tmp_path)
    outside = tmp_path / "outside.png"
    Image.new("RGB", (10, 10), "red").save(outside)
    panel = root / "pages" / "01" / "panels" / "p01.png"
    panel.unlink()
    panel.symlink_to(outside)

    with pytest.raises(ValueError, match="escapes"):
        safe_project_image(tmp_path / "projects", "demo", 1, panel_id="p01")


def test_web_command_starts_uvicorn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_project(tmp_path)
    _settings(tmp_path)
    called = {}

    def fake_run(application, *, host, port, log_level):
        called.update(host=host, port=port, log_level=log_level)

    monkeypatch.setattr("comic.web.server.uvicorn.run", fake_run)
    result = CliRunner().invoke(
        cli_app,
        ["web", "demo", "--config", str(tmp_path / "config.toml")],
    )

    assert result.exit_code == 0, result.output
    assert called == {"host": "127.0.0.1", "port": 8000, "log_level": "info"}
