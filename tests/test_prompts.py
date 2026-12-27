import json
from pathlib import Path

import pytest

from comic.prompts import (
    TEXT_NEGATIVE_PROMPT,
    build_negative_prompt,
    build_panel_prompt,
    load_characters,
)
from comic.schema import Character, Panel


def _panel(**overrides: object) -> Panel:
    data: dict = {
        "id": "p01",
        "slot": 0,
        "scene": "A quiet room at dusk",
        "shot": "wide",
        "characters": [],
        "mood": "",
        "seed": 42,
    }
    data.update(overrides)
    return Panel.model_validate(data)


def test_prompt_without_characters_or_style() -> None:
    prompt = build_panel_prompt(_panel(), {})
    assert prompt == "A quiet room at dusk, shot: wide"


def test_prompt_includes_style_and_mood() -> None:
    prompt = build_panel_prompt(_panel(mood="tense"), {}, style="inked comic art")
    assert prompt == "inked comic art, A quiet room at dusk, shot: wide, mood: tense"


def test_character_descriptions_are_verbatim_and_in_order() -> None:
    characters = {
        "mira": Character(id="mira", description=" short black hair, green jacket "),
        "rex": Character(id="rex", description="tall, bald, cybernetic arm"),
    }
    prompt = build_panel_prompt(
        _panel(characters=["mira", "rex"]), characters, style="style"
    )
    assert prompt == (
        "style, short black hair, green jacket, tall, bald, cybernetic arm, "
        "A quiet room at dusk, shot: wide"
    )


def test_unknown_character_raises() -> None:
    with pytest.raises(ValueError, match="unknown character"):
        build_panel_prompt(_panel(characters=["ghost"]), {})


def test_load_characters(tmp_path: Path) -> None:
    data = [
        {"id": "mira", "description": "short black hair"},
        {"id": "rex", "description": "tall, bald"},
    ]
    (tmp_path / "characters.json").write_text(json.dumps(data), encoding="utf-8")

    characters = load_characters(tmp_path)

    assert set(characters) == {"mira", "rex"}
    assert characters["mira"].description == "short black hair"


def test_load_characters_rejects_duplicate_ids(tmp_path: Path) -> None:
    data = [
        {"id": "mira", "description": "a"},
        {"id": "mira", "description": "b"},
    ]
    (tmp_path / "characters.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="unique"):
        load_characters(tmp_path)


def test_negative_prompt_blocks_text() -> None:
    assert "text" in build_negative_prompt()
    assert TEXT_NEGATIVE_PROMPT in build_negative_prompt()
    assert build_negative_prompt("blurry") == f"{TEXT_NEGATIVE_PROMPT}, blurry"
    assert build_negative_prompt("  ") == TEXT_NEGATIVE_PROMPT
