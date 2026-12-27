# AGENTS.md

Instructions for the coding agent working on this repository.
Read this file and `KONZEPT.md` (German design document) before making changes.
The user speaks German; reply to the user in German, but write code, comments, identifiers, commit messages and this repo's documentation in English.

## Project

A local tool that generates comic book pages with AI in three phases:

1. **plan**: an LLM (Qwen4-35B-A3B, quantized GGUF, served by `llama-server`) turns a story idea into a structured JSON page plan.
2. **render**: an image model (Qwen-Image-2.1, quantized GGUF, run through headless ComfyUI) turns each panel prompt into an image without any text in it.
3. **compose**: Pillow assembles the panels into a page and draws speech bubbles and captions.

Target machine: NVIDIA RTX 2080 Super (Turing, 8 GB VRAM), 32 GB RAM, Arch Linux, fully offline.

Platform notes:
- Turing has no native bf16 and no FP8 acceleration. Prefer GGUF models and fp16 compute. Do not assume FP8/int8-specific kernels or newer attention accelerators work; test first and report.
- Do not give install commands for other distributions. Use Arch conventions (`pacman`, AUR only if the user agrees). Python environments via `uv`; never `pip install` into the system Python.
- Do not install system packages or CUDA yourself. Tell the user what is needed and let them install it.

## Hard constraints

- **Never load the LLM and the image model at the same time.** Phases run strictly one after another. The code starts and stops `llama-server` and ComfyUI itself via `subprocess`, and must make sure the process is terminated, also on exceptions and Ctrl+C (use context managers / `try/finally`).
- **No text inside generated images.** Speech bubbles, captions and lettering are drawn in the compose phase.
- **The JSON files are the interface between phases.** Phases communicate only through files in `projects/<name>/`. No hidden in-memory state between phases.
- **The final image prompt is built by code**, not by the LLM: `style_prefix + character descriptions (verbatim from characters.json) + scene + shot + mood`.
- **The LLM chooses a layout template ID, never pixel coordinates.** Geometry lives in `layouts.py`.
- **No hardcoded paths, ports or model names.** Everything goes through `config.toml` (see Configuration).
- Scene descriptions (`scene` field) are always English. Dialog language comes from `project.json`.

## Tech stack

- Python 3.11+, managed with `uv` (fall back to `venv` + `pip` if `uv` is unavailable).
- `pydantic` v2 for all data models and for generating JSON schemas.
- `httpx` for HTTP (llama-server OpenAI-compatible API, ComfyUI API).
- `typer` for the CLI.
- `Pillow` for composition.
- `pytest` for tests, `ruff` for lint and format.
- Optional, only from milestone M6 on: `fastapi` + `uvicorn` for a local arrangement editor. Frontend is plain HTML/JS with Canvas or SVG, no Node toolchain and no frontend framework.
- Do not add new dependencies without a clear reason; mention any addition in your summary.

## CLI first, web editor second

The CLI is the primary interface. A small local web editor (M6, see `KONZEPT.md` section 12a) exists only for spatial arrangement: switching layouts, swapping panels, dragging speech bubbles, re-rolling a panel seed. Rules:

- The web backend must call the same functions as the CLI and must only read and write the project JSON files. No second data store, no database.
- The host is configurable (`web.host`, `web.port`). The default is `127.0.0.1`. The intended remote setup is an SSH tunnel from the client machine (`ssh -L 8000:127.0.0.1:8000 user@server`), which needs no code change. Binding to `0.0.0.0` or a LAN address is allowed only if the user sets it explicitly; in that case require a token (see below) and print a warning at startup.
- Remote use: the machine running the models is a headless server. The web editor and the CLI must work without any display or desktop session on that machine. Never open a browser, never use GUI libraries, never assume `$DISPLAY`.
- Optional token auth for the web editor: `web.token` in `config.toml`; if set, every request must carry it (header or cookie). Compare with `secrets.compare_digest`. No user accounts.
- Long-running jobs (`render`, `build`) must survive a closed terminal or SSH session when started under `tmux`, and must write progress to a log file in `projects/<name>/logs/` so the user can reconnect and check. Provide `comic status <name>` that shows which pages and panels are planned, rendered and composed.
- All images shown in the web editor are served by the backend from the project folder, with path checks that prevent access outside `projects/`.
- Only one GPU job at a time. Re-rendering from the web UI starts and stops ComfyUI with the same memory rules as the CLI.
- Do not start M6 before M4 works end to end.
- Because of the editor, bubble positions are stored as relative coordinates in the plan (`x`, `y` in 0..1 within the panel, optional `tail_x`, `tail_y`), not only as text anchors. Design `schema.py` accordingly from M0.

## Repository layout

```
src/comic/
  cli.py            # typer app: init, plan, render, compose, build
  config.py         # loads config.toml into a pydantic Settings model
  schema.py         # Project, Character, Page, Panel, Bubble, ...
  layouts.py        # layout templates: id -> slot rectangles (relative coordinates)
  prompts.py        # builds final image prompts from plan + characters + style
  planner.py        # phase 1: talks to llama-server, validates, retries
  llm_server.py     # start/stop/health-check llama-server
  render.py         # phase 2: ComfyUI client, resume logic
  comfy_server.py   # start/stop/health-check ComfyUI
  compose.py        # phase 3: Pillow composition, bubbles, export
  paths.py          # project directory helpers
  web/              # M6 only: FastAPI app + static/ (plain HTML/JS)
workflows/
  qwen_image_t2i.json   # ComfyUI API-format workflow with placeholders
tests/
projects/               # user data, git-ignored except examples/
config.toml             # local config, git-ignored
config.example.toml
```

## Commands

```
uv sync                         # install dependencies
uv run pytest                   # run tests
uv run ruff check . && uv run ruff format .
uv run comic init <name>
uv run comic plan <name> [--page N]
uv run comic render <name> [--page N] [--panel ID] [--seed S] [--force]
uv run comic compose <name> [--page N]
uv run comic build <name>
```

Run tests and ruff before declaring a task done.

## Configuration (`config.toml`)

Keys the code must read from config (extend as needed, keep `config.example.toml` in sync):

- `llama.server_binary`, `llama.model_path`, `llama.port`, `llama.ctx_size`, `llama.n_gpu_layers`, `llama.n_cpu_moe`, `llama.extra_args`
- `comfy.dir`, `comfy.port`, `comfy.extra_args` (e.g. `--lowvram`), `comfy.workflow`
- `defaults.page_width`, `defaults.page_height`, `defaults.font_path`

## Conventions

- Type hints everywhere. Public functions have short docstrings.
- Pure functions for geometry, prompt building and text wrapping so they are unit-testable without GPU.
- Network and process code is isolated in `llm_server.py`, `comfy_server.py`, `planner.py`, `render.py`. Tests for these use fakes/mocks; real-model tests are marked `@pytest.mark.gpu` and skipped by default.
- Never write outside `projects/<name>/` at runtime, except logs.
- Panels are written to disk as soon as they are generated. Rendering must be resumable: skip a panel if its PNG exists and its `.meta.json` has the same prompt and seed. `--force` overrides.
- Write a `<panel>.meta.json` next to every image: final prompt, seed, width, height, model/workflow name, timestamp.
- LLM calls: use JSON-schema constrained output generated from the pydantic models, validate the result, retry up to 2 times feeding the validation error back. Save raw responses for debugging under `projects/<name>/logs/`.
- Log to stderr with the `logging` module; the CLI prints concise progress for the user.

## Working method

Work in the milestones from `KONZEPT.md` section 12, in order:

1. M0 skeleton, schema, layouts, config, geometry tests
2. M1 compose with placeholder images and dummy dialog
3. M2 render (ComfyUI client and process management)
4. M3 plan (llama-server client)
5. M4 end-to-end `build`
6. M5 quality features
7. M6 optional web arrangement editor (only after M4 works)

Rules for each task:

- Do one milestone (or a clearly smaller step) at a time. Keep diffs focused.
- Before coding, state in 3 to 6 lines what you will change and which files you will touch.
- After coding, run tests and lint, and report what passed and what was not verified.
- Prefer a small working version over a big unfinished one.

## Do not guess. Verify or ask.

These details depend on the installed versions and must be checked, not invented:

- llama.cpp flags for MoE expert offloading (`--n-cpu-moe`, `-ot`) and for enabling/disabling thinking with the Qwen4 chat template. Run `llama-server --help` and read the output.
- Which ComfyUI-GGUF node/fork supports Qwen-Image-2.1, the exact loader node name, and which text-encoder file belongs to the chosen model. Inspect the installed `custom_nodes` and the exported workflow JSON.
- The node IDs in `workflows/qwen_image_t2i.json` that carry prompt, seed, width, height and output filename. Locate them by node class and title; make the mapping configurable.

- Whether Qwen-Image-2.1 GGUF produces valid images on this Turing GPU in fp16 (watch for black images or NaN), and the real time per panel at about 1 MP.
- Whether llama.cpp (CUDA build) works with flash attention on this GPU for the chosen quant.

If you cannot verify something locally, say so clearly and ask the user instead of writing plausible-looking code.

## Ask the user before

- Adding or removing dependencies, changing the project layout, or changing the JSON schema in a breaking way.
- Downloading models or large files, or running anything that needs the GPU for more than a few minutes.
- Deleting or overwriting anything inside `projects/`.

## Definition of done (per task)

- Code and tests are in place, `pytest` and `ruff` pass.
- New behavior is reachable from the CLI or covered by a test.
- `config.example.toml` and, if needed, `KONZEPT.md` are updated.
- The final message lists: what changed, how to run it, what is still unverified.
