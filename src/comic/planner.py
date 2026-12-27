"""Plan one comic page through an OpenAI-compatible LLM API (phase 1).

The LLM returns a page skeleton and panel details as JSON. The final Page
model, deterministic seeds, and all image-prompt decisions are made in code.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from comic.config import LlamaSettings, PlannerSettings, Settings
from comic.layouts import get_layout, layout_ids
from comic.llm_server import llm_server
from comic.paths import logs_dir, page_dir, project_dir
from comic.prompts import load_characters
from comic.schema import Bubble, Character, Page, Panel, Project

logger = logging.getLogger(__name__)

DEFAULT_REQUEST_TIMEOUT = 600.0
MAX_VALIDATION_ATTEMPTS = 3
_BUBBLE_ANCHORS = frozenset(
    {
        "top-left",
        "top-center",
        "top-right",
        "center",
        "bottom-left",
        "bottom-center",
        "bottom-right",
    }
)


class _PlannerModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PanelSkeleton(_PlannerModel):
    """One panel identifier and slot in the page skeleton."""

    id: str = Field(min_length=1)
    slot: int = Field(ge=0)


class PageSkeleton(_PlannerModel):
    """LLM output for planning step 1b."""

    page: int = Field(ge=1)
    layout: str = Field(min_length=1)
    beat: str = ""
    panels: list[PanelSkeleton] = Field(min_length=1)


class PanelDetails(_PlannerModel):
    """LLM output for one panel in planning step 1c."""

    id: str = Field(min_length=1)
    scene: str = Field(min_length=1)
    shot: str = Field(min_length=1)
    characters: list[str] = Field(default_factory=list)
    mood: str = ""
    bubbles: list[Bubble] = Field(default_factory=list)


class PageDetails(_PlannerModel):
    """LLM output for planning step 1c."""

    panels: list[PanelDetails] = Field(min_length=1)


class StoryBeat(_PlannerModel):
    """LLM output for planning step 1a."""

    page: int = Field(ge=1)
    text: str = Field(min_length=1)


@dataclass(frozen=True)
class LLMResult:
    """Raw API response and its extracted message content."""

    raw: dict[str, Any]
    content: str


class LlamaClient:
    """Thin client for schema-constrained chat completions."""

    def __init__(
        self,
        client: httpx.Client,
        settings: LlamaSettings,
        planner: PlannerSettings,
    ) -> None:
        self._client = client
        self._settings = settings
        self._planner = planner

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        schema: type[BaseModel],
        schema_name: str,
    ) -> LLMResult:
        """Request one JSON object using a Pydantic-generated schema."""
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": self._planner.temperature,
            "max_tokens": self._planner.max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": schema.model_json_schema(),
                    "strict": True,
                },
            },
        }
        if self._settings.model_name:
            payload["model"] = self._settings.model_name
        if self._planner.reasoning_effort:
            payload["reasoning_effort"] = self._planner.reasoning_effort

        response = self._client.post("/v1/chat/completions", json=payload)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("LLM response is not a JSON object")
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("LLM response has no chat completion content") from error
        if not isinstance(content, str):
            content = ""
        return LLMResult(raw=data, content=content)


def parse_json_object(content: str) -> dict[str, Any]:
    """Parse one JSON object from an LLM message."""
    try:
        value = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError(f"LLM response is not valid JSON: {error}") from error
    if not isinstance(value, dict):
        raise ValueError("LLM response must be a JSON object")
    return value


def panel_seed(project_name: str, page: int, panel_id: str) -> int:
    """Return a stable seed for one project/page/panel tuple."""
    digest = hashlib.sha256(f"{project_name}\0{page}\0{panel_id}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % 2_147_483_647


def next_page_number(project_root: str | Path) -> int:
    """Return the first page number without a plan.json."""
    pages_root = Path(project_root) / "pages"
    if not pages_root.is_dir():
        return 1
    planned: set[int] = set()
    for path in pages_root.iterdir():
        if path.is_dir() and path.name.isdigit() and (path / "plan.json").is_file():
            planned.add(int(path.name))
    number = 1
    while number in planned:
        number += 1
    return number


def load_story(project_root: str | Path, project: Project) -> str:
    """Read story.md, falling back to the project title and style."""
    path = Path(project_root) / "story.md"
    if path.is_file():
        story = path.read_text(encoding="utf-8").strip()
        if story:
            return story
    style = project.style.strip() or "not specified"
    return f"Title: {project.title}\nStyle: {style}"


def beat_path(project_root: str | Path, page_number: int) -> Path:
    """Return the separate story-beat JSON path for one page."""
    return page_dir(Path(project_root), page_number) / "beat.json"


def read_beat(project_root: str | Path, page_number: int) -> StoryBeat:
    """Read and validate one page's story beat."""
    beat = StoryBeat.model_validate_json(
        beat_path(project_root, page_number).read_text(encoding="utf-8")
    )
    validate_beat(beat, page_number=page_number)
    return beat


def write_beat(project_root: str | Path, beat: StoryBeat) -> Path:
    """Write one validated story beat without changing the page plan."""
    validate_beat(beat, page_number=beat.page)
    path = beat_path(Path(project_root), beat.page)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(beat.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def validate_beat(beat: StoryBeat, *, page_number: int) -> None:
    """Ensure a beat belongs to the requested page."""
    if beat.page != page_number:
        raise ValueError(
            f"beat page {beat.page} does not match requested {page_number}"
        )


def previous_page_summaries(project_root: str | Path, page_number: int) -> list[str]:
    """Return short beat summaries for earlier planned pages or beats."""
    pages_root = Path(project_root) / "pages"
    if not pages_root.is_dir():
        return []
    page_roots = [
        path for path in pages_root.iterdir() if path.is_dir() and path.name.isdigit()
    ]
    summaries: list[str] = []
    for page_root in sorted(page_roots, key=lambda path: int(path.name)):
        earlier_page = int(page_root.name)
        if earlier_page >= page_number:
            continue
        beat_file = beat_path(project_root, earlier_page)
        beat: StoryBeat | None = None
        if beat_file.is_file():
            try:
                beat = read_beat(project_root, earlier_page)
            except (ValidationError, ValueError, OSError):
                beat = None
        plan_path = page_root / "plan.json"
        if plan_path.is_file():
            previous = Page.model_validate_json(plan_path.read_text(encoding="utf-8"))
            beat_text = previous.beat or (beat.text if beat is not None else "")
            summaries.append(f"Page {previous.page}: {beat_text or 'planned'}")
        elif beat is not None:
            summaries.append(f"Page {beat.page}: {beat.text}")
    return summaries


def _layout_text() -> str:
    return "\n".join(
        f"- {layout_id}: {len(get_layout(layout_id).slots)} slot(s)"
        for layout_id in layout_ids()
    )


def _context_text(
    project: Project,
    story: str,
    characters: Mapping[str, Character],
    previous_summaries: list[str],
) -> str:
    if characters:
        character_text = "\n".join(
            f"- {character_id}: {character.description}"
            for character_id, character in characters.items()
        )
    else:
        character_text = "No fixed characters."
    previous_text = "\n".join(previous_summaries) or "None"
    return (
        f"Project title: {project.title}\n"
        f"Dialog language: {project.language}\n\n"
        f"Story/synopsis:\n{story}\n\n"
        f"Fixed characters:\n{character_text}\n\n"
        f"Previous page summaries:\n{previous_text}"
    )


def build_beat_prompt(
    project: Project,
    story: str,
    characters: Mapping[str, Character],
    previous_summaries: list[str],
    page_number: int,
) -> list[dict[str, str]]:
    """Build messages for planning step 1a."""
    system = (
        "You are writing one story beat for a comic book page. Return only "
        "JSON matching the supplied schema. Keep the beat concise and consistent "
        "with the synopsis, characters, and earlier beats. Do not choose layouts, "
        "panels, pixel coordinates, or a final image prompt."
    )
    user = (
        f"Page number: {page_number}\n\n"
        f"{_context_text(project, story, characters, previous_summaries)}\n\n"
        "Write the story beat for this page."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_skeleton_prompt(
    project: Project,
    story: str,
    characters: Mapping[str, Character],
    previous_summaries: list[str],
    page_number: int,
    beat: str | None = None,
) -> list[dict[str, str]]:
    """Build messages for planning step 1b."""
    system = (
        "You are planning one page of a comic book. Return only JSON matching "
        "the supplied schema. Choose a layout ID from the provided list and "
        "use every layout slot exactly once. Use unique panel IDs such as p01, "
        "p02. Never choose pixel coordinates or a final image prompt."
    )
    beat_text = f"Page beat:\n{beat}\n\n" if beat else ""
    user = (
        f"Page number: {page_number}\n\n"
        f"Available layouts:\n{_layout_text()}\n\n"
        f"{_context_text(project, story, characters, previous_summaries)}\n\n"
        f"{beat_text}"
        "Create the page skeleton for this page. The next step will add "
        "scene, shot, mood, character, and dialog details."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def build_details_prompt(
    project: Project,
    story: str,
    characters: Mapping[str, Character],
    previous_summaries: list[str],
    skeleton: PageSkeleton,
) -> list[dict[str, str]]:
    """Build messages for planning step 1c."""
    system = (
        "You are adding details to every panel in the supplied page skeleton. "
        "Return only JSON matching the supplied schema and preserve panel IDs. "
        "Every scene must be English. Use only the supplied character IDs. "
        f"Dialog and captions must use {project.language}. Do not put dialogue, "
        "captions, letters, or other text in a scene. Never choose pixel "
        "coordinates or write a final image prompt. Leave bubble x, y, tail_x, "
        "and tail_y unset; use only the anchor field."
    )
    user = (
        f"Page skeleton:\n{skeleton.model_dump_json(indent=2)}\n\n"
        f"{_context_text(project, story, characters, previous_summaries)}\n\n"
        "Return details for every panel in the skeleton."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _validate_panel_id(panel_id: str) -> None:
    if (
        panel_id in {".", ".."}
        or Path(panel_id).name != panel_id
        or "/" in panel_id
        or "\\" in panel_id
    ):
        raise ValueError(f"unsafe panel id: {panel_id!r}")


def validate_skeleton(skeleton: PageSkeleton, *, page_number: int) -> None:
    """Validate page number, layout, IDs, and complete slot usage."""
    if skeleton.page != page_number:
        raise ValueError(
            f"skeleton page {skeleton.page} does not match requested {page_number}"
        )
    layout = get_layout(skeleton.layout)
    expected_slots = set(range(len(layout.slots)))
    ids: list[str] = []
    slots: list[int] = []
    for panel in skeleton.panels:
        _validate_panel_id(panel.id)
        if panel.slot not in expected_slots:
            raise ValueError(
                f"slot {panel.slot} is not available in layout {skeleton.layout!r}"
            )
        ids.append(panel.id)
        slots.append(panel.slot)
    if len(ids) != len(set(ids)):
        raise ValueError("panel ids must be unique")
    if len(slots) != len(set(slots)) or set(slots) != expected_slots:
        raise ValueError("skeleton must use every layout slot exactly once")


def validate_details(
    details: PageDetails,
    skeleton: PageSkeleton,
    characters: Mapping[str, Character],
) -> None:
    """Validate detail IDs, character references, and bubble anchors."""
    expected_ids = {panel.id for panel in skeleton.panels}
    ids = [panel.id for panel in details.panels]
    if len(ids) != len(set(ids)) or set(ids) != expected_ids:
        raise ValueError("panel details must match the skeleton IDs exactly")
    for panel in details.panels:
        unknown = set(panel.characters) - set(characters)
        if unknown:
            raise ValueError(f"unknown character IDs: {sorted(unknown)}")
        for bubble in panel.bubbles:
            if bubble.x is None and bubble.anchor not in _BUBBLE_ANCHORS:
                raise ValueError(f"unsupported bubble anchor: {bubble.anchor!r}")


def build_page(
    skeleton: PageSkeleton,
    details: PageDetails,
    characters: Mapping[str, Character],
    *,
    project_name: str,
) -> Page:
    """Merge validated LLM output into a Page with deterministic seeds."""
    validate_skeleton(skeleton, page_number=skeleton.page)
    validate_details(details, skeleton, characters)
    by_id = {panel.id: panel for panel in details.panels}
    panels: list[Panel] = []
    for skeleton_panel in skeleton.panels:
        detail = by_id[skeleton_panel.id]
        panels.append(
            Panel(
                id=detail.id,
                slot=skeleton_panel.slot,
                scene=detail.scene,
                shot=detail.shot,
                characters=detail.characters,
                mood=detail.mood,
                seed=panel_seed(project_name, skeleton.page, detail.id),
                bubbles=detail.bubbles,
            )
        )
    return Page(
        page=skeleton.page,
        layout=skeleton.layout,
        beat=skeleton.beat,
        panels=panels,
    )


T = TypeVar("T", bound=BaseModel)


def _request_validated(
    client: LlamaClient,
    *,
    model_cls: type[T],
    schema_name: str,
    messages: list[dict[str, str]],
    stage: str,
    log_dir: Path,
    page_number: int,
    validate: Callable[[T], None] | None = None,
) -> T:
    """Request JSON, validate it, and retry twice with the error feedback."""
    retry_messages = list(messages)
    last_error = "no response"
    for attempt in range(1, MAX_VALIDATION_ATTEMPTS + 1):
        result = client.chat(
            retry_messages,
            schema=model_cls,
            schema_name=schema_name,
        )
        log_path = log_dir / f"plan-{page_number:02d}-{stage}-{attempt}.json"
        log_path.write_text(
            json.dumps(result.raw, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            instance = model_cls.model_validate(parse_json_object(result.content))
            if validate is not None:
                validate(instance)
            return instance
        except (ValidationError, ValueError) as error:
            last_error = str(error)
            retry_messages = [
                *retry_messages,
                {
                    "role": "user",
                    "content": (
                        f"The previous response failed validation: {last_error}. "
                        "Return corrected JSON only."
                    ),
                },
            ]
    raise ValueError(
        f"{stage} failed after {MAX_VALIDATION_ATTEMPTS} attempts: {last_error}"
    )


def _generate_beat(
    client: LlamaClient,
    project_root: Path,
    project: Project,
    story: str,
    characters: Mapping[str, Character],
    previous: list[str],
    page_number: int,
    log_dir: Path,
) -> StoryBeat:
    """Request, validate, and save one story beat through an active client."""
    beat = _request_validated(
        client,
        model_cls=StoryBeat,
        schema_name="story_beat",
        messages=build_beat_prompt(project, story, characters, previous, page_number),
        stage="beat",
        log_dir=log_dir,
        page_number=page_number,
        validate=lambda value: validate_beat(value, page_number=page_number),
    )
    write_beat(project_root, beat)
    return beat


def plan_beat(
    settings: Settings,
    name: str,
    *,
    page: int | None = None,
    force: bool = False,
) -> Path:
    """Generate one story beat without creating a page plan."""
    project_root = project_dir(settings.paths.projects_root, name)
    if not project_root.is_dir():
        raise FileNotFoundError(f"project not found: {project_root}")
    project = Project.model_validate_json(
        (project_root / "project.json").read_text(encoding="utf-8")
    )
    characters = load_characters(project_root)
    page_number = page if page is not None else next_page_number(project_root)
    path = beat_path(project_root, page_number)
    if path.exists() and not force:
        return path
    story = load_story(project_root, project)
    previous = previous_page_summaries(project_root, page_number)
    log_dir = logs_dir(project_root)
    log_dir.mkdir(parents=True, exist_ok=True)
    with (
        llm_server(settings.llama, log_file=log_dir / "llm.log") as base_url,
        httpx.Client(base_url=base_url, timeout=DEFAULT_REQUEST_TIMEOUT) as http_client,
    ):
        client = LlamaClient(http_client, settings.llama, settings.planner)
        _generate_beat(
            client,
            project_root,
            project,
            story,
            characters,
            previous,
            page_number,
            log_dir,
        )
    return path


def plan_project(
    settings: Settings,
    name: str,
    *,
    page: int | None = None,
    force: bool = False,
    from_beats: bool = False,
) -> Path:
    """Plan one page and write its plan.json, starting the LLM server."""
    project_root = project_dir(settings.paths.projects_root, name)
    if not project_root.is_dir():
        raise FileNotFoundError(f"project not found: {project_root}")
    project = Project.model_validate_json(
        (project_root / "project.json").read_text(encoding="utf-8")
    )
    characters = load_characters(project_root)
    page_number = page if page is not None else next_page_number(project_root)
    page_root = page_dir(project_root, page_number)
    plan_path = page_root / "plan.json"
    if plan_path.exists() and not force:
        raise FileExistsError(f"page plan already exists: {plan_path}")

    story = load_story(project_root, project)
    previous = previous_page_summaries(project_root, page_number)
    log_dir = logs_dir(project_root)
    log_dir.mkdir(parents=True, exist_ok=True)
    beat: StoryBeat | None = None
    if from_beats and beat_path(project_root, page_number).is_file():
        beat = read_beat(project_root, page_number)

    with (
        llm_server(settings.llama, log_file=log_dir / "llm.log") as base_url,
        httpx.Client(base_url=base_url, timeout=DEFAULT_REQUEST_TIMEOUT) as http_client,
    ):
        client = LlamaClient(http_client, settings.llama, settings.planner)
        if from_beats and beat is None:
            beat = _generate_beat(
                client,
                project_root,
                project,
                story,
                characters,
                previous,
                page_number,
                log_dir,
            )
        skeleton_messages = build_skeleton_prompt(
            project,
            story,
            characters,
            previous,
            page_number,
            beat=beat.text if beat is not None else None,
        )
        skeleton = _request_validated(
            client,
            model_cls=PageSkeleton,
            schema_name="page_skeleton",
            messages=skeleton_messages,
            stage="skeleton",
            log_dir=log_dir,
            page_number=page_number,
            validate=lambda value: validate_skeleton(value, page_number=page_number),
        )
        if beat is not None:
            skeleton.beat = beat.text
        details_messages = build_details_prompt(
            project, story, characters, previous, skeleton
        )
        details = _request_validated(
            client,
            model_cls=PageDetails,
            schema_name="page_details",
            messages=details_messages,
            stage="details",
            log_dir=log_dir,
            page_number=page_number,
            validate=lambda value: validate_details(value, skeleton, characters),
        )
        page_plan = build_page(skeleton, details, characters, project_name=name)

    page_root.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(page_plan.model_dump_json(indent=2) + "\n", encoding="utf-8")
    logger.info("planned page %s to %s", page_number, plan_path)
    return plan_path
