"""Data models shared by comic project JSON files."""

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _ComicModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BubbleType(StrEnum):
    """Supported bubble types."""

    SPEECH = "speech"
    CAPTION = "caption"


class Bubble(_ComicModel):
    """A speech bubble or caption with optional relative positioning."""

    type: BubbleType
    text: str = Field(min_length=1)
    speaker: str | None = None
    anchor: str = "top-left"
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    tail_x: float | None = Field(default=None, ge=0, le=1)
    tail_y: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def validate_bubble(self) -> Self:
        """Validate related bubble fields."""
        if (self.x is None) != (self.y is None):
            raise ValueError("x and y must be provided together")
        if (self.tail_x is None) != (self.tail_y is None):
            raise ValueError("tail_x and tail_y must be provided together")
        if self.type == BubbleType.SPEECH and not self.speaker:
            raise ValueError("speech bubbles require a speaker")
        return self


class Panel(_ComicModel):
    """One panel in a page plan."""

    id: str = Field(min_length=1)
    slot: int = Field(ge=0)
    scene: str = Field(min_length=1)
    shot: str = Field(min_length=1)
    characters: list[str] = Field(default_factory=list)
    mood: str = ""
    seed: int = Field(ge=0)
    bubbles: list[Bubble] = Field(default_factory=list)


class Page(_ComicModel):
    """A page plan referencing a layout template."""

    page: int = Field(ge=1)
    layout: str = Field(min_length=1)
    beat: str = ""
    panels: list[Panel] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_panels(self) -> Self:
        """Ensure panel identifiers and layout slots are unique."""
        panel_ids = [panel.id for panel in self.panels]
        if len(panel_ids) != len(set(panel_ids)):
            raise ValueError("panel ids must be unique")
        slots = [panel.slot for panel in self.panels]
        if len(slots) != len(set(slots)):
            raise ValueError("panel slots must be unique")
        return self


class Project(_ComicModel):
    """Project-level settings stored in project.json."""

    title: str = Field(min_length=1)
    style: str = ""
    language: str = Field(min_length=1)
    page_width: int = Field(gt=0)
    page_height: int = Field(gt=0)


class Character(_ComicModel):
    """A reusable character description stored in characters.json."""

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
