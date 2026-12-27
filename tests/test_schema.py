import pytest
from pydantic import ValidationError

from comic.schema import Bubble, BubbleType, Character, Page, Panel, Project


def _panel(panel_id: str = "p01", slot: int = 0) -> Panel:
    return Panel(
        id=panel_id,
        slot=slot,
        scene="A quiet room",
        shot="wide",
        characters=["mira"],
        mood="calm",
        seed=42,
    )


def test_project_and_character_models() -> None:
    project = Project(
        title="Test comic",
        style="Ink",
        language="de",
        page_width=1800,
        page_height=2700,
    )
    character = Character(id="mira", description="A young inventor")

    assert project.page_width == 1800
    assert character.description == "A young inventor"


def test_page_json_round_trip() -> None:
    page = Page(
        page=1,
        layout="two_rows",
        beat="A discovery",
        panels=[
            _panel(),
            Panel(
                id="p02",
                slot=1,
                scene="Mira opens a door",
                shot="medium",
                seed=43,
                bubbles=[
                    Bubble(
                        type=BubbleType.CAPTION,
                        text="Three years without a signal.",
                        x=0.1,
                        y=0.1,
                    )
                ],
            ),
        ],
    )

    restored = Page.model_validate_json(page.model_dump_json())

    assert restored == page


def test_page_rejects_duplicate_panel_ids() -> None:
    with pytest.raises(ValidationError, match="panel ids must be unique"):
        Page(page=1, layout="two_rows", panels=[_panel(), _panel()])


def test_page_rejects_duplicate_slots() -> None:
    with pytest.raises(ValidationError, match="panel slots must be unique"):
        Page(
            page=1,
            layout="two_rows",
            panels=[_panel("p01", 0), _panel("p02", 0)],
        )


def test_speech_bubble_requires_speaker() -> None:
    with pytest.raises(ValidationError, match="speech bubbles require a speaker"):
        Bubble(type=BubbleType.SPEECH, text="Hello")


def test_bubble_coordinates_must_be_complete() -> None:
    with pytest.raises(ValidationError, match="x and y must be provided together"):
        Bubble(type=BubbleType.CAPTION, text="Caption", x=0.2)


def test_bubble_coordinates_must_be_within_panel() -> None:
    with pytest.raises(ValidationError):
        Bubble(
            type=BubbleType.CAPTION,
            text="Caption",
            x=1.1,
            y=0.5,
        )
