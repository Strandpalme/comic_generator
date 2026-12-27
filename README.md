# Comic Generator

A local, offline comic page generator. M0 provides the data models,
configuration loading, layout geometry, and project path helpers. M1 adds
Pillow-based page composition with placeholder panels and dialog. M2 adds
ComfyUI panel rendering; M3 adds LLM server management and two-step page
planning through llama-server or Strata. M4 adds the end-to-end `build`
orchestration for one or multiple pages.

Installation of the external components (CUDA, llama.cpp, ComfyUI, models)
is documented in German: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## Development

Python 3.11 or newer and `uv` are required.

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Configuration

Copy `config.example.toml` to `config.toml` and adjust the local paths and
server settings. Set `paths.projects_root` to the directory containing your
projects. The local configuration and `projects/` directory are ignored by
Git.

`llama.server_type` selects `llama` (the default) or `strata`. `model_name` is
the optional OpenAI API identifier, and `server_cwd` optionally sets the
server working directory. The `[planner]` block configures `reasoning_effort`,
`temperature`, and `max_tokens`; empty `reasoning_effort` uses the server
default. Set `defaults.font_path` to a Unicode font that supports the
project's dialog language.

## Plan a page

Create a project with:

```bash
uv run comic init <name> [--title T] [--language de] [--style S]
```

This writes `projects/<name>/project.json`, `characters.json`, and the
`pages/` and `logs/` folders. Page size defaults come from `config.toml`.
Optionally write `projects/<name>/story.md` with the synopsis and fill in
`characters.json`; without `story.md`, the title and style are used as the
synopsis.

Plan the first unplanned page, or select one explicitly:

```bash
uv run comic plan <name> [--page N] [--force]
```

The planner makes separate 1b (layout and slots) and 1c (panel details) LLM
calls with Pydantic-generated JSON schemas. It validates responses, retries
twice with error feedback, and assigns deterministic panel seeds in code.
Existing plans are not overwritten without `--force`. The LLM server is
started and stopped by the command; do not run ComfyUI at the same time.
Server output is written to `projects/<name>/logs/llm.log`, and raw planning
responses to `projects/<name>/logs/plan-*.json`. Bubble coordinates are left
unset by the planner; it uses anchors so the composition code remains in
control of geometry.

## Compose a page

After planning (or manually creating `pages/NN/plan.json`), run:

```bash
uv run comic compose <name> [--page N]
```

Existing `pages/NN/panels/<id>.png` files are used when present. Missing panel
images are replaced by text-free placeholders. The composed page is written to
`pages/NN/page.png`.

## Check progress

```bash
uv run comic status <name>
```

Shows which pages are planned, how many panel images exist, and which pages
are composed. Useful over SSH/tmux while long renders run.

## Render panels

```bash
uv run comic render <name> [--page N] [--panel ID] [--seed S] [--force]
uv run comic render <name> --dry-run
```

`--dry-run` prints the final prompt and target resolution per panel without
starting ComfyUI. Real renders start headless ComfyUI, render each missing
panel, and stop the server again. Panels are skipped when their PNG and
`.meta.json` already match prompt and seed (`--force` overrides). Requires
`comfy.dir` and an API-format workflow file plus the `[comfy.nodes]` mapping
in `config.toml`. ComfyUI output is logged to `projects/<name>/logs/comfy.log`.

## Build a project

```bash
uv run comic build <name> [--page N | --pages N] [--force]
```

`build` plans missing pages, renders the selected panels, and composes the
selected pages in that order. Without options it builds all existing plans,
or page 1 when no plan exists. `--page N` selects one page; `--pages N`
selects the next N pages starting at the first unplanned page. Existing plans
are reused, and `--force` re-renders panels without replacing plans.

The LLM server is stopped before ComfyUI starts, and ComfyUI is stopped before
composition. If every selected panel is already current, ComfyUI is not
started. Server and raw planning logs remain under `projects/<name>/logs/`;
use `comic status <name>` to inspect progress.

## Project layout

The `src/comic/` package contains the application code. The JSON files under
`projects/<name>/` are the interface between the planning, rendering, and
composition phases. `llm_server.py` manages the LLM subprocess,
`planner.py` implements the two planning steps, `build.py` orchestrates the
end-to-end phases, and `prompts.py` assembles the final image prompt by code:
style prefix + verbatim character descriptions +
scene + shot + mood, plus a text-avoidance negative prompt (generated images
never contain text).
