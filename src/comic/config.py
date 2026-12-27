"""Configuration loading for the comic generator."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PathsSettings(_ConfigModel):
    """Filesystem locations used by the command-line interface."""

    projects_root: str


class LlamaSettings(_ConfigModel):
    """Settings for the llama.cpp server."""

    server_binary: str
    model_path: str
    port: int = Field(ge=1, le=65535)
    ctx_size: int = Field(gt=0)
    n_gpu_layers: int
    n_cpu_moe: int = Field(ge=0)
    extra_args: list[str] = Field(default_factory=list)


class NodeMapping(_ConfigModel):
    """Points at one node input inside the ComfyUI workflow JSON."""

    node: str = Field(min_length=1)
    input: str = Field(min_length=1)


class ComfyNodes(_ConfigModel):
    """Workflow node mapping for the values the render phase replaces."""

    positive_prompt: NodeMapping
    negative_prompt: NodeMapping | None = None
    seed: NodeMapping
    width: NodeMapping
    height: NodeMapping
    filename_prefix: NodeMapping


class ComfySettings(_ConfigModel):
    """Settings for the headless ComfyUI server."""

    dir: str
    port: int = Field(ge=1, le=65535)
    python: str = ""
    extra_args: list[str] = Field(default_factory=list)
    workflow: str
    nodes: ComfyNodes


class DefaultsSettings(_ConfigModel):
    """Default page geometry and font settings."""

    page_width: int = Field(gt=0)
    page_height: int = Field(gt=0)
    font_path: str
    render_max_pixels: int = Field(default=1_000_000, gt=0)
    render_multiple: int = Field(default=16, gt=0)


class Settings(_ConfigModel):
    """Validated application configuration."""

    paths: PathsSettings
    llama: LlamaSettings
    comfy: ComfySettings
    defaults: DefaultsSettings


def load_settings(path: str | Path | None = None) -> Settings:
    """Load and validate settings from a TOML file."""
    config_path = Path(path) if path is not None else Path("config.toml")
    with config_path.open("rb") as config_file:
        data = tomllib.load(config_file)
    return Settings.model_validate(data)
