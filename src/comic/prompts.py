"""Build final image prompts from plan, characters, and style.

The final prompt is always assembled by code, never by the LLM:
``style_prefix + character descriptions (verbatim) + scene + shot + mood``.
Scene descriptions are always English.
"""

import json
from collections.abc import Mapping
from pathlib import Path

from comic.schema import Character, Panel

# Hard rule: generated images must never contain text. The negative prompt
# reinforces this at the sampler level.
TEXT_NEGATIVE_PROMPT = (
    "text, words, letters, numbers, watermark, signature, "
    "speech bubble, caption, title, logo"
)


def load_characters(project_root: str | Path) -> dict[str, Character]:
    """Load characters.json from a project directory, keyed by character id."""
    path = Path(project_root) / "characters.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    characters = [Character.model_validate(entry) for entry in data]
    by_id = {character.id: character for character in characters}
    if len(by_id) != len(characters):
        raise ValueError("character ids must be unique")
    return by_id


def build_negative_prompt(extra: str = "") -> str:
    """Return the text-avoidance negative prompt plus optional extras."""
    parts = [TEXT_NEGATIVE_PROMPT]
    if extra.strip():
        parts.append(extra.strip())
    return ", ".join(parts)


def build_panel_prompt(
    panel: Panel,
    characters: Mapping[str, Character],
    style: str = "",
) -> str:
    """Assemble the final image prompt for one panel.

    Character descriptions are inserted verbatim from characters.json.
    Raises ValueError when the panel references an unknown character id.
    """
    parts: list[str] = []
    if style.strip():
        parts.append(style.strip())
    for character_id in panel.characters:
        try:
            character = characters[character_id]
        except KeyError:
            raise ValueError(
                f"panel {panel.id!r} references unknown character {character_id!r}"
            ) from None
        parts.append(character.description.strip())
    parts.append(panel.scene.strip())
    if panel.shot.strip():
        parts.append(f"shot: {panel.shot.strip()}")
    if panel.mood.strip():
        parts.append(f"mood: {panel.mood.strip()}")
    return ", ".join(part for part in parts if part)
