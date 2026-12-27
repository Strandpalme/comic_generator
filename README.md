# Comic Generator

A local, offline comic page generator. M0 provides the data models,
configuration loading, layout geometry, and project path helpers. M1 adds
Pillow-based page composition with placeholder panels and dialog.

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

## Compose a page

Create a project with:

```bash
uv run comic init <name> [--title T] [--language de] [--style S]
```

This writes `projects/<name>/project.json`, `characters.json`, and the
`pages/` and `logs/` folders. Page size defaults come from `config.toml`.

Then create `pages/NN/plan.json` using the Pydantic models, and run:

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

## Project layout

The `src/comic/` package contains the application code. The JSON files under
`projects/<name>/` are the interface between the planning, rendering, and
composition phases. `prompts.py` assembles the final image prompt by code:
style prefix + verbatim character descriptions + scene + shot + mood, plus a
text-avoidance negative prompt (generated images never contain text).
