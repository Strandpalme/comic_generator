"""Configuration loading for the comic generator."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PathsSettings(_ConfigModel):
    """Filesystem locations used by the command-line interface."""

    projects_root: str


class LlamaSettings(_ConfigModel):
    """Settings for an OpenAI-compatible LLM server."""

    server_binary: str
    model_path: str
    model_name: str = ""
    server_type: Literal["llama", "strata"] = "llama"
    server_cwd: str = ""
    port: int = Field(ge=1, le=65535)
    ctx_size: int = Field(gt=0)
    n_gpu_layers: int
    n_cpu_moe: int = Field(ge=0)
    extra_args: list[str] = Field(default_factory=list)


class PlannerSettings(_ConfigModel):
    """Request settings for the planning phase."""

    # Empty omits reasoning_effort, allowing the server default to apply.
    reasoning_effort: str = ""
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=4096, gt=0)


class NodeMapping(_ConfigModel):
    """Points at one node input inside the ComfyUI workflow JSON."""

    node: str = Field(min_length=1)
    input: str = Field(min_length=1)


class ComfyNodes(_ConfigModel):
    """Workflow node mapping for the values the render phase replaces."""

    positive_prompt: NodeMapping
    negative_prompt: NodeMapping | None = None
    seed: NodeMapping
    width: NodeMapping | None = None
    height: NodeMapping | None = None
    filename_prefix: NodeMapping
    reference_source: NodeMapping | None = None
    reference_images: NodeMapping | None = None
    reference_resolution: NodeMapping | None = None


class ComfySettings(_ConfigModel):
    """Settings for the headless ComfyUI server."""

    dir: str
    port: int = Field(ge=1, le=65535)
    python: str = ""
    extra_args: list[str] = Field(default_factory=list)
    workflow: str
    nodes: ComfyNodes
    reference_workflow: str = ""
    # Maximum reference-image encoding size; multiples of 32 keep ComfyUI happy.
    reference_resolution_max: int = Field(default=512, gt=0, multiple_of=32)
    reference_nodes: ComfyNodes | None = None


class DefaultsSettings(_ConfigModel):
    """Default page geometry and font settings."""

    page_width: int = Field(gt=0)
    page_height: int = Field(gt=0)
    font_path: str
    render_max_pixels: int = Field(default=1_000_000, gt=0)
    render_multiple: int = Field(default=16, gt=0)


class WebSettings(_ConfigModel):
    """Local web arrangement editor settings."""

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    token: str = ""


class Settings(_ConfigModel):
    """Validated application configuration."""

    paths: PathsSettings
    llama: LlamaSettings
    planner: PlannerSettings = Field(default_factory=PlannerSettings)
    comfy: ComfySettings
    defaults: DefaultsSettings
    web: WebSettings = Field(default_factory=WebSettings)


def load_settings(path: str | Path | None = None) -> Settings:
    """Load and validate settings from a TOML file."""
    config_path = Path(path) if path is not None else Path("config.toml")
    with config_path.open("rb") as config_file:
        data = tomllib.load(config_file)
    return Settings.model_validate(data)
