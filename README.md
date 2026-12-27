# Comic Generator

A local, offline comic page generator. M0 provides the data models,
configuration loading, layout geometry, and project path helpers. M1 adds
Pillow-based page composition with placeholder panels and dialog. M2 adds
ComfyUI panel rendering; M3 adds LLM server management and two-step page
planning through llama-server or Strata. M4 adds the end-to-end `build`
orchestration for one or multiple pages. M5 adds optional story beats,
character-reference rendering, bubble tails, and PDF export. M6 adds the
optional local web arrangement editor; the CLI remains the primary interface.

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

The current suite has **166 passing tests**; Ruff and the lockfile/diff checks
also pass. GPU smoke tests are separate and are not required for the unit suite.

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

### Optional story beats (M5)

The three-step planning flow can generate a separate story beat (1a) before
the page skeleton (1b) and panel details (1c):

```bash
uv run comic beats <name> [--page N] [--force]
uv run comic plan <name> --from-beats
# Or use beats while building missing pages:
uv run comic build <name> --from-beats
```

A beat is stored as `projects/<name>/pages/NN/beat.json` and is reused by
later planning calls. Existing beats are only replaced with `--force`.
Earlier planned pages and available beats provide short context for subsequent
pages. Without `--from-beats`, planning retains the original two-step behavior.

## Compose a page

After planning (or manually creating `pages/NN/plan.json`), run:

```bash
uv run comic compose <name> [--page N]
```

Existing `pages/NN/panels/<id>.png` files are used when present. Missing panel
images are replaced by text-free placeholders. The composed page is written to
`pages/NN/page.png`. Bubbles support optional relative `tail_x` and `tail_y`
coordinates (0..1 within the panel), with an anchor-based fallback.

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

### Character references (M5, opt-in)

Generate one character sheet per entry in `characters.json` with the normal
text-to-image workflow:

```bash
uv run comic references <name> [--force]
```

The images and their metadata are stored in `projects/<name>/references/`.
To use them for character-consistent panel rendering, set an API-format edit
workflow and its node mapping in `config.toml`:

```toml
[comfy]
reference_workflow = "workflows/qwen_image_2_1_edit.json"
reference_resolution_max = 512

[comfy.reference_nodes]
positive_prompt = { node = "6", input = "prompt" }
negative_prompt = { node = "6", input = "negative_prompt" }
seed = { node = "3", input = "seed" }
width = { node = "5", input = "width" }
height = { node = "5", input = "height" }
filename_prefix = { node = "9", input = "filename_prefix" }
reference_source = { node = "10", input = "image" }
reference_images = { node = "6", input = "images" }
reference_resolution = { node = "6", input = "resolution" }
```

The bundled edit workflow uses ComfyUI's `TextEncodeQwenImage21` node and
supports up to 16 references. Its explicit `EmptySD3LatentImage` node keeps the
panel geometry independent of the reference image's aspect ratio;
`reference_resolution_max` limits reference encoding (512 by default for 8 GB
VRAM). Panels with characters require their reference files and use the edit
workflow; panels without characters keep using the normal workflow.
Reference images and resolution, prompt, negative prompt, seed, workflow
content, and reference-content hashes participate in resume checks. Generated
images and metadata use atomic same-directory writes. With
`reference_workflow` empty (the default), existing text-to-image rendering is
unchanged.

## Build a project

```bash
uv run comic build <name> [--page N | --pages N] [--force] [--from-beats]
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

## Export a PDF (M5)

After composing all planned pages, export them in page order:

```bash
uv run comic pdf <name> [--config config.toml]
```

The result is `projects/<name>/comic.pdf`. Export fails if a planned page has
no composed `page.png`, rather than silently producing an incomplete comic.
The PDF writer uses Pillow and adds no new dependency.

## Web arrangement editor (M6)

The optional local editor provides page and panel previews, layout switching,
panel slot swapping, bubble text/type editing, relative bubble dragging, seed
re-rolls, and panel re-rendering. It uses the same JSON plans and the same
`render_project()` and `compose_project_page()` functions as the CLI. It does
not provide story planning or model management.

Install the locked dependencies and start it for an existing project:

```bash
uv sync
uv run comic web <name> [--config config.toml]
```

The default bind address is `127.0.0.1:8000`; no browser is opened on the
headless machine. For a laptop, use an SSH tunnel and then open
`http://localhost:8000` in the laptop browser:

```bash
ssh -L 8000:127.0.0.1:8000 user@server
```

Run the server under `tmux` when long renders should survive a disconnected
SSH session. Panel renders still use headless ComfyUI and write progress to
`projects/<name>/logs/comfy.log`; use `comic status <name>` for phase status.
Only one web render runs at a time.

`[web]` in `config.toml` controls `host`, `port`, and `token`. Keep the
loopback default for SSH tunnels. A non-loopback bind requires `web.token`
and prints a startup warning. With a token, the browser uses HTTP Basic
authentication with the token as password; API clients can also send
`X-Comic-Token`, a Bearer token, or the `comic_token` cookie. Every route,
including static files and images, requires the token when it is configured.

## Project layout

The `src/comic/` package contains the application code. The JSON files under
`projects/<name>/` are the interface between the planning, rendering, and
composition phases. `llm_server.py` manages the LLM subprocess,
`planner.py` implements the two planning steps and optional story beats,
`references.py` generates character sheets, `pdf.py` exports composed pages,
`build.py` orchestrates the end-to-end phases, and `prompts.py` assembles the
final image prompt by code:
style prefix + verbatim character descriptions +
scene + shot + mood, plus a text-avoidance negative prompt (generated images
never contain text).
