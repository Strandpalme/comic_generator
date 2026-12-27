import contextlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

import comic.planner as planner_module
from comic.config import Settings, load_settings
from comic.init import init_project
from comic.planner import (
    PageDetails,
    PageSkeleton,
    StoryBeat,
    beat_path,
    build_page,
    next_page_number,
    panel_seed,
    parse_json_object,
    plan_beat,
    plan_project,
    previous_page_summaries,
    read_beat,
    validate_details,
    write_beat,
)
from comic.schema import Character, Page

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config.example.toml"


def _settings(tmp_path: Path) -> Settings:
    data = EXAMPLE_CONFIG.read_text(encoding="utf-8")
    data = data.replace(
        'projects_root = "projects"', f'projects_root = "{tmp_path.as_posix()}"'
    )
    config_path = tmp_path / "config.toml"
    config_path.write_text(data, encoding="utf-8")
    return load_settings(config_path)


def _project(tmp_path: Path) -> Path:
    root = init_project(
        tmp_path,
        "demo",
        title="Demo",
        language="de",
        style="ink",
        page_width=400,
        page_height=600,
    )
    (root / "characters.json").write_text(
        json.dumps([{"id": "mira", "description": "A young inventor"}]),
        encoding="utf-8",
    )
    (root / "story.md").write_text(
        "Mira entdeckt einen roten Kometen über den Bergen.", encoding="utf-8"
    )
    return root


def _install_fake_api(
    monkeypatch: pytest.MonkeyPatch, responses: list[str]
) -> list[dict[str, Any]]:
    requests: list[dict[str, Any]] = []
    response_iterator = iter(responses)

    class FakeClient:
        def __enter__(self) -> "FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, path: str, json: dict[str, Any]) -> httpx.Response:
            requests.append(json)
            content = next(response_iterator)
            request = httpx.Request("POST", f"http://fake{path}")
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": content}}]},
                request=request,
            )

    def client_factory(*args: object, **kwargs: object) -> FakeClient:
        return FakeClient()

    @contextlib.contextmanager
    def fake_server(settings: object, log_file: Path | None = None):
        yield "http://fake"

    monkeypatch.setattr(planner_module.httpx, "Client", client_factory)
    monkeypatch.setattr(planner_module, "llm_server", fake_server)
    return requests


def test_next_page_number_skips_planned_pages(tmp_path: Path) -> None:
    for number in (1, 3):
        page_root = tmp_path / "pages" / f"{number:02d}"
        page_root.mkdir(parents=True)
        (page_root / "plan.json").write_text("{}", encoding="utf-8")

    assert next_page_number(tmp_path) == 2


def test_previous_summaries_use_numeric_order_and_beat_fallback(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path)
    for number in (2, 10):
        page_root = root / "pages" / f"{number:02d}"
        page_root.mkdir(parents=True)
        (page_root / "plan.json").write_text(
            Page(page=number, layout="full_splash").model_dump_json(),
            encoding="utf-8",
        )
    write_beat(root, StoryBeat(page=2, text="Beat aus Seite zwei"))
    (root / "pages" / "10" / "plan.json").write_text(
        Page(
            page=10, layout="full_splash", beat="Beat aus Seite zehn"
        ).model_dump_json(),
        encoding="utf-8",
    )

    assert previous_page_summaries(root, 11) == [
        "Page 2: Beat aus Seite zwei",
        "Page 10: Beat aus Seite zehn",
    ]


def test_parse_json_object_rejects_non_object() -> None:
    with pytest.raises(ValueError, match="JSON object"):
        parse_json_object("[]")


def test_build_page_assigns_stable_seed_and_validates_characters() -> None:
    skeleton = PageSkeleton(
        page=1,
        layout="full_splash",
        panels=[{"id": "p01", "slot": 0}],
    )
    details = PageDetails(
        panels=[
            {
                "id": "p01",
                "scene": "A young inventor in a quiet room",
                "shot": "medium",
                "characters": ["mira"],
            }
        ]
    )
    characters = {"mira": Character(id="mira", description="A young inventor")}

    page = build_page(skeleton, details, characters, project_name="demo")

    assert page.panels[0].seed == panel_seed("demo", 1, "p01")
    assert (
        page.panels[0].seed
        == build_page(skeleton, details, characters, project_name="demo").panels[0].seed
    )

    details.panels[0].characters = ["unknown"]
    with pytest.raises(ValueError, match="unknown character"):
        validate_details(details, skeleton, characters)


def test_plan_project_retries_validation_and_writes_json_and_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    settings = _settings(tmp_path)
    settings.llama.model_name = "test-model"
    settings.planner.reasoning_effort = "off"
    responses = [
        json.dumps(
            {
                "page": 2,
                "layout": "full_splash",
                "panels": [{"id": "p01", "slot": 0}],
            }
        ),
        json.dumps(
            {
                "page": 1,
                "layout": "full_splash",
                "beat": "Eine Entdeckung",
                "panels": [{"id": "p01", "slot": 0}],
            }
        ),
        json.dumps(
            {
                "panels": [
                    {
                        "id": "p01",
                        "scene": "A red comet over quiet blue mountains",
                        "shot": "wide",
                        "characters": ["mira"],
                        "mood": "calm",
                        "bubbles": [{"type": "caption", "text": "Ein Caption"}],
                    }
                ]
            }
        ),
    ]
    requests = _install_fake_api(monkeypatch, responses)

    output = plan_project(settings, "demo")

    assert output == tmp_path / "demo" / "pages" / "01" / "plan.json"
    page = Page.model_validate_json(output.read_text(encoding="utf-8"))
    assert page.layout == "full_splash"
    assert page.panels[0].scene == "A red comet over quiet blue mountains"
    assert page.panels[0].seed == panel_seed("demo", 1, "p01")
    assert len(requests) == 3
    assert "failed validation" in requests[1]["messages"][-1]["content"]
    assert "tail_x" in requests[2]["messages"][0]["content"]
    for request in requests:
        assert request["model"] == "test-model"
        assert request["reasoning_effort"] == "off"
        assert request["response_format"]["type"] == "json_schema"
    logs = tmp_path / "demo" / "logs"
    assert (logs / "plan-01-skeleton-1.json").is_file()
    assert (logs / "plan-01-skeleton-2.json").is_file()
    assert (logs / "plan-01-details-1.json").is_file()


def test_plan_project_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    root = _project(tmp_path)
    settings = _settings(tmp_path)
    plan_path = root / "pages" / "01" / "plan.json"
    plan_path.parent.mkdir(parents=True)
    plan_path.write_text("existing", encoding="utf-8")

    with pytest.raises(FileExistsError, match="already exists"):
        plan_project(settings, "demo", page=1)

    assert plan_path.read_text(encoding="utf-8") == "existing"


def test_previous_page_summaries_include_only_earlier_beats(tmp_path: Path) -> None:
    root = _project(tmp_path)
    for number, beat in ((1, "Erste Seite"), (2, "Zweite Seite")):
        page_root = root / "pages" / f"{number:02d}"
        page_root.mkdir(parents=True)
        page = Page(page=number, layout="full_splash", beat=beat)
        (page_root / "plan.json").write_text(page.model_dump_json(), encoding="utf-8")

    assert previous_page_summaries(root, 1) == []
    assert previous_page_summaries(root, 2) == ["Page 1: Erste Seite"]
    assert previous_page_summaries(root, 3) == [
        "Page 1: Erste Seite",
        "Page 2: Zweite Seite",
    ]


def test_plan_from_beats_generates_and_uses_story_beat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    settings = _settings(tmp_path)
    responses = [
        json.dumps({"page": 1, "text": "Mira entdeckt den Kometen."}),
        json.dumps(
            {
                "page": 1,
                "layout": "full_splash",
                "panels": [{"id": "p01", "slot": 0}],
            }
        ),
        json.dumps(
            {
                "panels": [
                    {
                        "id": "p01",
                        "scene": "A red comet over quiet blue mountains",
                        "shot": "wide",
                        "characters": ["mira"],
                        "mood": "calm",
                        "bubbles": [],
                    }
                ]
            }
        ),
    ]
    requests = _install_fake_api(monkeypatch, responses)

    output = plan_project(settings, "demo", from_beats=True)

    page = Page.model_validate_json(output.read_text(encoding="utf-8"))
    assert page.beat == "Mira entdeckt den Kometen."
    assert read_beat(tmp_path / "demo", 1).text == page.beat
    assert len(requests) == 3
    assert requests[0]["response_format"]["json_schema"]["name"] == "story_beat"
    assert "Mira entdeckt den Kometen." in requests[1]["messages"][1]["content"]
    assert (tmp_path / "demo" / "logs" / "plan-01-beat-1.json").is_file()


def test_plan_beat_reuses_existing_beat_without_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    settings = _settings(tmp_path)
    path = beat_path(root, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_beat(root, StoryBeat(page=1, text="Vorhandener Beat"))
    requests = _install_fake_api(monkeypatch, [])

    assert plan_beat(settings, "demo", page=1) == path
    assert requests == []


def test_previous_summaries_include_unplanned_beat_files(tmp_path: Path) -> None:
    root = _project(tmp_path)
    write_beat(root, StoryBeat(page=1, text="Erster Beat"))

    assert previous_page_summaries(root, 2) == ["Page 1: Erster Beat"]
