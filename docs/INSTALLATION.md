# Installation guide and checklist

## Scope and current status

This guide is adapted for the verified local machine: Arch Linux, NVIDIA RTX 2080
SUPER (Turing, 8 GB VRAM, compute capability 7.5), with the existing NVIDIA
driver and CUDA installation. The target deployment is headless; the current
graphical session must be taken into account when measuring VRAM.

Completed installation and preparation steps:

- created the comic-generator Python environment with Python 3.13.13;
- cloned ComfyUI and created its Python 3.13 environment;
- installed PyTorch `2.14.1+cu130`, torchvision `0.29.1+cu130`, and the
  remaining ComfyUI requirements;
- installed the `leejet/ComfyUI-GGUF` custom node and its Python requirements;
- started ComfyUI headless for health and node-schema checks, then stopped it;
- inspected the existing Hugging Face cache and selected the cached Qwen
  Image 2.1 GGUF diffusion model and INT8-ConvRot text encoder;
- downloaded the official Comfy-Org Qwen Image 2.1 VAE after explicit approval;
- created symlinks for the cached GGUF and text encoder in ComfyUI's model
  directories;
- created an API-format workflow and a git-ignored local `config.toml`;
- ran the project tests, Ruff, JSON/link checks, and configuration/workflow
  substitution checks successfully;
- completed one real panel render smoke test with the cached Qwen Image 2.1
  GGUF model;
- ran short Turing render verification with a 2-step baseline, `float16` and
  `bfloat16` loader variants, and a 20-step baseline;
- completed a 992×992, 50-step render with the production settings;
- implemented M5 story beats, optional character-reference rendering, bubble
  tails, and PDF export;
- validated the reference-edit workflow with ComfyUI and completed a reduced-step
  reference/edit/compose/PDF smoke test;
- implemented the M6 local web arrangement editor with FastAPI, Uvicorn, and
  a static SVG/HTML/JavaScript frontend.

No system packages were changed. No LLM model was downloaded. The existing
Strata Qwen4-35B-A3B installation was selected, added to the local
configuration, and verified with a short live server/API test. M3 includes
LLM process management and a two-step planner, verified with fake-API tests
and a real `comic plan` smoke test. M4 build orchestration is implemented and
covered by non-GPU integration tests and a real reduced-step two-model smoke
test. One real panel render smoke test was completed successfully. M5 adds
optional story beats, character references, bubble tails, and PDF export; its
reduced-step GPU smoke test and ComfyUI schema validation succeeded. M6 adds
the local web arrangement editor; the CLI remains the primary interface.
Short and production-settings Turing render results are documented below;
repeated controlled quality, VRAM, and timing verification remain open.

> **Pipeline rule:** the LLM and the image model must never be loaded at the
> same time. The CLI manages ComfyUI and the LLM server through context
> managers. `build` sequences plan, render, and compose phases. A reduced-step
> smoke test verified the handoff with both models; a full-resolution
> production build remains a separate verification step.

## Checklist

- [x] Verify the existing NVIDIA driver and CUDA installation.
- [x] Verify the existing build tools (`git`, `cmake`, `base-devel`).
- [x] Locate the existing `llama-server` binary and inspect its flags.
- [x] Create the comic-generator Python environment with Python 3.13.
- [x] Clone the ComfyUI source code.
- [x] Create the ComfyUI Python environment and install a compatible PyTorch build.
- [x] Install the remaining ComfyUI requirements and verify dependency consistency.
- [x] Start ComfyUI headless and complete a health check.
- [x] Install and inspect the GGUF custom node.
- [x] Inspect the existing Hugging Face cache and select image-model components.
- [x] Download and inspect the official Qwen Image 2.1 VAE.
- [x] Link the cached GGUF and text encoder into ComfyUI.
- [x] Create an API-format workflow and determine its actual node IDs.
- [x] Write the git-ignored local `config.toml`.
- [x] Run the project tests and Ruff checks.
- [x] Run non-GPU configuration and workflow substitution checks.
- [x] Select and configure the existing Strata Qwen4 GGUF model/server.
- [x] Run a short Strata OpenAI API smoke test.
- [x] Implement LLM server management for llama-server and Strata.
- [x] Implement the two-step page planner with JSON-schema validation and retries.
- [x] Install `jsonschema` in Strata's Python environment after approval.
- [x] Run a real `comic plan` smoke test with Strata structured output.
- [x] Implement the M4 `build` command and end-to-end pipeline.
- [x] Run a real reduced-step two-model `comic build` smoke test.
- [x] Run one real panel render smoke test.
- [x] Run short Turing render verification (2-step baseline, fp16/bf16, and 20-step baseline).
- [x] Run a 992×992/50-step render with the production settings.
- [x] Implement and test M5 story beats, references, bubble tails, and PDF export.
- [x] Validate the M5 edit workflow with ComfyUI.
- [x] Run the reduced-step M5 reference/edit/compose/PDF smoke test.
- [x] Render and visually check three ~1 MP/20-step Tilli reference/edit panels.
- [x] Implement and test the M6 local web arrangement editor.
- [ ] Repeat controlled 1 MP/50-step Turing verification (VRAM, quality, and timing).
- [ ] Evaluate repeated 50-step production-resolution reference/edit quality and character consistency.
- [ ] Investigate the ComfyUI `invalid value encountered in cast` warning and verify black/NaN behavior.

## 1. Existing driver, CUDA, and build tools

The following components are already present and were checked without
installing anything:

| Component | Observed state |
|---|---|
| GPU | NVIDIA GeForce RTX 2080 SUPER, 8192 MiB, compute capability 7.5 |
| NVIDIA driver | `nvidia-open-lts 1:620.85.02-6`, `nvidia-utils 620.85.02-1` |
| CUDA toolkit | `cuda 13.5.1-1`, `nvcc` release 13.5 |
| CUDA target | `nvcc --list-gpu-code` includes `sm_75` |
| Build tools | `git`, `cmake`, and `base-devel` are installed |

Useful read-only checks:

```bash
nvidia-smi
nvcc --version
nvcc --list-gpu-code | grep sm_75
```

The earlier draft's `sudo pacman -Syu nvidia nvidia-utils cuda` command is not
the right instruction for this machine: the local package database does not
contain a package named `nvidia`, and `-Syu` would also request a full system
upgrade. Keep the working driver/CUDA installation unless the user explicitly
decides otherwise. System package installation remains a user action.

## 2. LLM server: Strata Qwen4

The user selected the existing Strata installation for Qwen4-35B-A3B. No LLM
model was downloaded. Strata uses its own `q4-lite` engine and prepared model
layout; its files must not be assigned blindly to the vanilla `llama-server`.

The selected local files are:

- native GGUF model view: `/home/kevin/.local/share/strata/Strata-data/models/qwen4-35b-a3b/trunk40.gguf`;
- Strata run configuration: `/home/kevin/.local/share/strata/install/strata-qwen4-35b-a3b-ud-q4_k_xl.json`;
- OpenAI-compatible Python server: `/home/kevin/.local/share/strata/terminal/0.1.78/serve/server.py`;
- Strata Python interpreter: `/home/kevin/.local/share/strata/terminal/0.1.78/python/bin/python3.12`;
- engine: `/home/kevin/.local/share/strata/components/shapes/q4_lite/engine/0.1.79-linux-x86_64-cuda-cuda13/strata`.

The run configuration supplies the tokenizer, PLE shard, expert profile and GPU
settings. The local `config.toml` records the native model in `model_path` and
places the server script and arguments after `server_binary` in `extra_args`.
The equivalent server command is:

```bash
/home/kevin/.local/share/strata/terminal/0.1.78/python/bin/python3.12 \
  /home/kevin/.local/share/strata/terminal/0.1.78/serve/server.py \
  --engine strata \
  --config /home/kevin/.local/share/strata/install/strata-qwen4-35b-a3b-ud-q4_k_xl.json \
  --host 127.0.0.1 \
  --port 8080
```

The server is bound to localhost and is started without `--open`, so it does
not open a browser. The inspected run configuration contains no API key; do not
expose this port to other machines without adding authentication. The existing
`n_gpu_layers` and `n_cpu_moe` keys remain for schema compatibility, but
Strata's run configuration controls GPU and MoE placement.

The Python server's `--help` output was inspected successfully. The server,
engine, tokenizer and run-configuration paths exist, and `load_settings()`
accepts the local configuration.

A short live test was then completed with the approved server command:

- the server started on `127.0.0.1:8080` without opening a browser, and the
  Qwen4 model loaded successfully;
- `/health` and `/v1/models` returned HTTP 200, reported the model as loaded,
  and confirmed the 262144-token context;
- a chat completion with `reasoning_effort = "off"` and `max_tokens = 16`
  returned HTTP 200, content `OK`, `finish_reason = "stop"`, two completion
  tokens and zero reasoning tokens; the tiny request ran at about 25.8 tokens/s;
- the server was stopped afterwards. Ports 8080 and 8188 were free, no relevant
  server process remained, and `nvidia-smi` showed 271 MiB used again.

The test log is `projects/smoke_qwen21/logs/strata-live-test.log`; it contains
no error or out-of-memory markers. During loading, RAM was tight (about 3.2 GiB
available and no swap), so the sequential LLM/image phases remain important.
The observed GPU use was not a controlled peak measurement.

M3 now provides `llm_server.py`, `planner.py`, and `comic plan`. The local
configuration uses `server_type = "strata"`, `server_cwd`, and the API
`model_name`; the optional `[planner]` block controls `reasoning_effort`,
`temperature`, and `max_tokens`. Existing configurations default to
`server_type = "llama"` and need no migration. The planner makes separate 1b
and 1c requests with Pydantic-generated JSON schemas, validates the results,
retries twice with error feedback, and writes raw responses under the project
`logs/` directory. Its unit tests use a fake API. A real `comic plan` smoke
test then completed for `m3_plan_smoke`: both calls returned HTTP 200, the
three-row plan contained three panels with deterministic seeds, English
scenes, and German dialog, and raw responses were saved. `comic render
--dry-run` built all final prompts without starting ComfyUI, and Strata was
stopped afterwards.

After explicit approval, `jsonschema 4.26.0` was installed with `uv` into
Strata's own Python environment. Strata's `prepare_format()` was verified with
a schema without starting the model, so server-side schema validation is now
available for planner requests.

The local `defaults.font_path` is `/usr/share/fonts/TTF/DejaVuSans.ttf` so
German dialog renders with the required Unicode characters. A separate
placeholder composition, `projects/m3_plan_smoke/pages/01/page_unicode.png`,
was visually checked successfully. The first test plan predates the prompt
rule that leaves bubble coordinates unset; future plans use anchors only.

The older vanilla binary `/home/kevin/.unsloth/llama.cpp/build/bin/llama-server`
was inspected previously (version `1.1.1-dev`, build 13171), but it is not the
selected server for this Strata installation. Its `--help` flags do not verify
Strata model compatibility; in particular, `-ot` means `--override-tensor`,
not MoE offloading.

## 3. Comic-generator Python environment

The following command was run successfully:

```bash
uv sync --directory /home/kevin/projects/comic_generator --python 3.13
```

It created `/home/kevin/projects/comic_generator/.venv` with CPython 3.13.13 and
installed the locked project and development dependencies. The project imports
`httpx`, `pydantic`, `Pillow`, and `typer` successfully from that environment.

Run the project checks with:

```bash
uv run --directory /home/kevin/projects/comic_generator pytest
uv run --directory /home/kevin/projects/comic_generator ruff check .
uv run --directory /home/kevin/projects/comic_generator ruff format --check .
```

## 4. ComfyUI source checkout

The source-only installation was performed with:

```bash
git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /home/kevin/ComfyUI
```

Observed source revision:

```text
3640a9fa3db75e9cfc47a5f6f80e20f0ed6008ed
```

The environment and dependencies were installed with:

```bash
uv venv --python 3.13 /home/kevin/ComfyUI/.venv
uv pip install --index-strategy unsafe-best-match \
  --python /home/kevin/ComfyUI/.venv/bin/python \
  'torch==2.14.1+cu130' 'torchvision==0.29.1+cu130' \
  --index-url https://download.pytorch.org/whl/cu130 \
  --extra-index-url https://pypi.org/simple
uv pip install --python /home/kevin/ComfyUI/.venv/bin/python \
  -r /home/kevin/ComfyUI/requirements.txt
```

The local ComfyUI documentation recommends stable `cu130` PyTorch for this
version; the earlier `cu126` suggestion was not used. The installed versions
are `torch 2.14.1+cu130` and `torchvision 0.29.1+cu130`. After the GGUF node
requirements were installed, `uv pip check` reported all 109 packages as
compatible.

A small CUDA tensor operation succeeded. The observed device was
`NVIDIA GeForce RTX 2080 SUPER`, compute capability `(7, 5)`, with
`cuda_available=True`.

ComfyUI was started on `127.0.0.1:8188` first with custom nodes disabled for a
health check and then with the GGUF node enabled for node-schema queries. The
`/system_stats` health check returned ComfyUI 0.50.0, Python 3.13.13,
PyTorch 2.14.1+cu130, and the RTX 2080 Super. The test server was stopped
afterwards and port 8188 is free again. The startup log recommends
`/api/system_stats` for future health checks.

## 5. GGUF custom node and models

The GGUF node was cloned with:

```bash
git clone --depth 1 https://github.com/leejet/ComfyUI-GGUF \
  /home/kevin/ComfyUI/custom_nodes/ComfyUI-GGUF
uv pip install --python /home/kevin/ComfyUI/.venv/bin/python \
  -r /home/kevin/ComfyUI/custom_nodes/ComfyUI-GGUF/requirements.txt
```

Observed node revision:

```text
ff8d48666758866bcc9e93b22e1e07cb636e084f
```

The installed node registers `UnetLoaderGGUF`, `UnetLoaderGGUFAdvanced`, and
`CLIPLoaderGGUF`. Its loader code contains `qwen_image21` architecture support.
The node README contains outdated fork references, so compatibility statements
in this guide are based on the inspected code and ComfyUI's `/object_info`
responses rather than on the README.

### Cached diffusion model and text encoder

The following existing cache files were linked into ComfyUI without copying the
large files:

| Component | Cache snapshot | ComfyUI link |
|---|---|---|
| Diffusion model | `models--unsloth--Qwen-Image-2.1-GGUF/snapshots/2c31ccd392b367a6637841a143813320a02dff55/qwen-image-2.1-Q4_K_M.gguf` | `/home/kevin/ComfyUI/models/diffusion_models/qwen-image-2.1-Q4_K_M.gguf` |
| Text encoder | `models--unsloth--Qwen-Image-2.1-FP8/snapshots/bb21a8ba7f0371c19ad1f72c82a5e8fc10f39939/Qwen-Image-2.1-text_encoder-INT8-ConvRot.safetensors` | `/home/kevin/ComfyUI/models/text_encoders/Qwen-Image-2.1-text_encoder-INT8-ConvRot.safetensors` |

The diffusion file is 4,199,565,024 bytes and has GGUF magic/version 3. The
text encoder is 9,349,769,248 bytes and is a safetensors file with INT8-ConvRot
quantization metadata. The workflow uses the standard `CLIPLoader` with
`type = "qwen_image"`; the GGUF loader is used for the diffusion model.

The unquantized `unsloth/Qwen-Image-2.1` snapshot is incomplete: its transformer
shards are missing. It was not used. The cached Diffusers-style VAE was also not
used because its `norm.gamma` keys do not match the inspected ComfyUI loader's
conversion marker. The official Comfy-Org VAE was downloaded instead with the
user's approval.

### Official VAE

Downloaded file:

```text
/home/kevin/ComfyUI/models/vae/qwen_image_2.1_vae_bf16.safetensors
```

Source:

```text
https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors
```

Observed size: 675,509,688 bytes. Its safetensors header identifies
`qwen_image_2.1_vae` and contains the Qwen Image 2.1 decoder keys expected by
the inspected ComfyUI loader. This is a header check, not a successful VAE
load or decode test.

## 6. Workflow and node mapping

The API-format workflow is:

```text
/home/kevin/projects/comic_generator/workflows/qwen_image_t2i.json
```

It contains nine nodes with these IDs and classes:

| ID | Class | Purpose |
|---|---|---|
| `1` | `UnetLoaderGGUF` | Load the cached GGUF diffusion model |
| `2` | `CLIPLoader` | Load the cached text encoder with `type = "qwen_image"` |
| `3` | `KSampler` | Sample with seed, prompt, and latent inputs |
| `4` | `VAELoader` | Load the official VAE |
| `5` | `EmptySD3LatentImage` | Create the panel latent with configurable width and height |
| `6` | `CLIPTextEncode` | Positive prompt |
| `7` | `CLIPTextEncode` | Negative prompt |
| `8` | `VAEDecode` | Decode the sampled latent |
| `9` | `SaveImage` | Save the rendered image |

The local `config.toml` maps the values replaced by `render.py` as follows:

| Setting | Node and input |
|---|---|
| `positive_prompt` | node `6`, input `text` |
| `negative_prompt` | node `7`, input `text` |
| `seed` | node `3`, input `seed` |
| `width` | node `5`, input `width` |
| `height` | node `5`, input `height` |
| `filename_prefix` | node `9`, input `filename_prefix` |

The optional M5 edit workflow is
`workflows/qwen_image_2_1_edit.json`. It uses ComfyUI's
`TextEncodeQwenImage21` node: positive conditioning is output `0`, negative
conditioning output `1`, and the latent output `2`. Node `10` is the
`LoadImage` template for character references; additional references clone
that node. The dynamic input keys are `images.image_1` through
`images.image_16` (up to 16 references). An `EmptySD3LatentImage` node (`5`)
provides the panel latent with configurable width and height, so a portrait
reference cannot change the requested panel geometry. Configure it with
`comfy.reference_workflow`, `comfy.reference_resolution_max` (default 512 for
8 GB VRAM), and `[comfy.reference_nodes]`; the example mapping in
`config.example.toml` matches this bundled workflow. The original T2I workflow
is unchanged.

The sampler starts with 50 steps, CFG 4, `euler`, and `simple`, based on the
local Qwen blueprint. The smoke test completed all 50 steps successfully with
`--lowvram`. Further quality and performance evaluation and repeated controlled
VRAM measurements remain open.

The local `config.toml` is git-ignored. `config.example.toml` remains the
portable example and is covered by the project tests. Use absolute paths for
local configuration where possible. `comfy_server.py` does not expand `~`, and
relative workflow paths are resolved from the current working directory.

## 7. Tests and smoke tests

The project checks were run successfully:

```text
166 passed, 1 warning in 4.23s
All checks passed!
47 files already formatted
```

The warning is a Starlette deprecation notice about `httpx` with
`starlette.testclient`; it does not fail the suite. M3 and M4 add
process-manager, planner, retry, cleanup, build-orchestration, and CLI tests.
M5 adds beat, PDF, bubble-tail, reference-workflow, resume-metadata, and
CLI-integration tests. These use fake HTTP APIs and fake subprocesses; they
do not load a model. The M4 integration test also writes a real composed
`page.png` with fake panel images.

`git diff --check` also passed. A separate non-GPU script verified that:

- the workflow is valid JSON with nine unique node IDs and valid links;
- `load_settings()` accepts the local `config.toml`;
- `apply_workflow()` replaces prompt, negative prompt, seed, dimensions, and
  filename prefix;
- all three model links resolve to existing files.

A real `comic render` smoke test was completed for `smoke_qwen21`, page 1,
panel `p01`. The manually created `plan.json` was validated, and the CLI dry
run reported `816×1232` at seed `42`. ComfyUI completed `50/50` steps in
`13:33` (about `16.3 s/step`), wrote `pages/01/panels/p01.png` (816×1232 RGBA,
1,238,217 bytes) and `p01.meta.json`, and was stopped afterwards. `comic status`
reports `planned, panels 1/1 rendered`. The PNG was opened and verified
successfully; no error markers were found in the ComfyUI log. That render test
predated M3 and used a manually created `plan.json`; M3 now provides
`comic plan` for future plans.

This was one successful Qwen Image 2.1 GGUF render with `--lowvram`; it does
not constitute a full Turing verification.

### Short Turing render matrix

The git-ignored `projects/turing_render_verify/` project used separate
configurations and workflows, so the production `config.toml` and the original
50-step workflow were not changed. Every short test used the same prompt, seed
`42`, a 256×256 panel, and `--lowvram`. No LLM server was started for these
render-only tests.

| Variant | Sampler steps | ComfyUI prompt time | VRAM peak | Result |
|---|---:|---:|---:|---|
| Default `UnetLoaderGGUF` | 2/2 | 26.17 s | 7527 MiB | Valid, non-black but abstract test image |
| Advanced loader, `dequant_dtype = "float16"` | 2/2 | 25.84 s | 7474 MiB | Valid PNG; pixels identical to the default variant |
| Advanced loader, `dequant_dtype = "bfloat16"` | 2/2 | 26.72 s | 7609 MiB | Valid PNG with different pixels |
| Default loader | 20/20 | 60.00 s | 7520 MiB | Valid image with a recognizable comet and mountain landscape |

All four CLI processes exited with status 0, wrote valid PNG and metadata
files, and stopped ComfyUI afterwards. The 20-step run took about 1.87 s per
sampler iteration; the prompt time also includes model/VAE work. The two-step
images are not a quality assessment. The 20-step image was visually inspected;
full-resolution quality and consistency still need evaluation.

The `float16` result does **not** establish that forced float16 dequantization
is safer or faster: at this tiny resolution it was pixel-identical to the
default run. The `bfloat16` difference also does not establish better quality.
Repeated, controlled tests at the production resolution and step count are
required before choosing a dtype.

The VRAM values are peaks from `nvidia-smi` samples taken every 0.2 seconds.
They include the graphical session and other GPU users, so they are not
model-only or controlled peak measurements. ComfyUI logged
`RuntimeWarning: invalid value encountered in cast` in the three 2-step runs
(default, `float16`, and `bfloat16`). It did not appear in the 20-step or the
production-settings run. The warning remains to be investigated; the affected
runs must not be described as proof of NaN-free or black-image-free inference.
The installed GGUF node exposes no FP8 option, and FP8 was not tested.

Detailed measurements and logs are in
`projects/turing_render_verify/logs/comparison-summary.json` and the
`vram-*.log`, `render-*-cli.log`, and `comfy.log` files in the same directory.

### Production-settings render

A separate page (`pages/05`) then used the unchanged production `config.toml`
and `workflows/qwen_image_t2i.json`: 50 steps, `render_max_pixels = 1000000`,
`--lowvram`, and no LLM server. The dry run selected 992×992 (984,064 pixels).
The render completed `50/50` steps in `00:14:28` (868 seconds, about 16.93 s
per sampler iteration), with a sampled VRAM peak of 7615 MiB. It wrote a valid
992×992 PNG (1,307,514 bytes) and metadata; the image was visually inspected
and shows the comet and mountain scene.

The first attempt was stopped before completion because the default 900 s
HTTP timeout was expected to be too short for this render. The successful
rerun used the same orchestration with a test-only 1800 s timeout; no
repository code or configuration was changed. The partial attempt produced no
panel output.

This is one successful production-settings render, not a repeated controlled
stability or quality study. Further prompts, resolutions, dtype comparisons,
and flash-attention tests remain open. Detailed results are in
`logs/render-production-summary.json` and
`logs/vram-production-final-summary.json`.

## 8. M4 build orchestration

`src/comic/build.py` provides `build_project()` and the CLI command
`comic build`. The command plans missing pages, renders the selected panels,
and composes the selected pages in that order. The LLM server is stopped
before ComfyUI starts, and ComfyUI is stopped before composition.

Page selection is explicit and resumable:

- `--page N` builds exactly one page;
- `--pages N` builds the next N pages starting at the first unplanned page;
- without either option, all existing plans are built, or page 1 is planned
  when the project has no plans;
- existing `plan.json` files are reused, while missing pages are planned in
  order so earlier beat summaries are available to later pages;
- `--force` re-renders panels but never replaces an existing plan.

`render_project()` accepts the build's explicit `page_numbers` list and uses
one ComfyUI context for all selected pages. It checks panel PNG and metadata
files before starting the server; if every selected panel is current, no
ComfyUI process is started. Composition still writes the selected `page.png`
files after rendering finishes.

The non-GPU M4 integration test runs the real build orchestration with a fake
LLM, fake ComfyUI panel writer, and real composition, and verifies the panel,
metadata, and `page.png` outputs.

A real reduced-step build then completed for `m4_build_smoke` using its
separate `config-smoke.toml` and `workflow-smoke.json` (2 sampler steps,
250000-pixel render limit, 2048 planning tokens). It produced a `one_plus_two`
plan with three panels; every panel completed `2/2` steps and wrote a valid
PNG and metadata file, and `page.png` is a valid 1800×2700 image. The logs
show Strata stopping before ComfyUI started, and both servers stopping after
the build. Ports 8080 and 8188 were free afterwards, and no error markers were
found. The original configuration and 50-step workflow were not changed.

A direct resume check confirmed that all three panels are up to date and that
`render_project()` does not start ComfyUI when no render is pending. The
reduced step count and resolution verify orchestration and model handoff, not
final image quality or production performance.

## 9. M5 quality features

M5 implements the remaining quality milestone without changing the default
text-to-image path:

- **Story beats (1a):** `comic beats <name> [--page N] [--force]` writes
  `pages/NN/beat.json`. `comic plan <name> --from-beats` and
  `comic build <name> --from-beats` generate or reuse that beat before the
  existing skeleton and details steps. Earlier plans and beats provide short
  context for later pages.
- **Character references (stage 2):** `comic references <name> [--force]`
  generates character sheets with the normal T2I workflow and stores them in
  `references/`. Set `comfy.reference_workflow` and
  `[comfy.reference_nodes]` to opt into the bundled edit workflow for panels
  with characters. The default remains `reference_workflow = ""`.
- **Bubble tails:** composition accepts optional relative `tail_x` and
  `tail_y` coordinates, with anchor-based fallback and panel-boundary clamping.
- **PDF export:** `comic pdf <name> [--config config.toml]` writes
  `projects/<name>/comic.pdf`. Every planned page must have a composed
  `page.png`; incomplete projects are rejected instead of silently omitted.
- **Safe resume and writes:** metadata includes the negative prompt, workflow
  content hash, and reference-content hashes. Generated images and metadata
  are written through same-directory temporary files and atomically renamed.

The M5 code adds no Python dependency. The edit workflow was validated by
ComfyUI itself with `VALID True`; the validation log is
`projects/turing_render_verify/logs/m5-schema-validation.log`.

### Reduced-step M5 smoke test

The isolated `projects/m5_smoke/` project used separate 2-step workflows and a
256×256 render limit. It did not modify the production configuration or the
original 50-step workflow.

1. `comic references m5_smoke` generated `references/mira.png` (256×256,
   79,844 bytes) and `mira.meta.json`, using seed `2137962274` and
   `workflow-t2i.json`. ComfyUI completed `2/2` steps in 26.01 seconds.
2. `comic render m5_smoke --page 1 --force` started ComfyUI with the
   project-local reference input directory and generated
   `pages/01/panels/p01.png` (256×256, 93,100 bytes). ComfyUI completed `2/2`
   steps in 31.14 seconds. The metadata records `workflow-edit.json`,
   `reference_images = ["mira.png"]`, `reference_resolution = 256`, and seed
   `42`.
3. `comic compose m5_smoke --page 1` produced a valid 1024×1024 RGB
   `pages/01/page.png` (466,114 bytes). The bubble tail was visually checked.
4. `comic pdf m5_smoke` produced a valid 71,658-byte PDF with a `%PDF-1.4`
   header.

The two-step images are abstract and are **not** a character-consistency or
final-quality assessment. ComfyUI was stopped after the tests.

### Tilli real-render test

The separate `projects/tilli_test/` project uses the supplied `Tilli.png` as a
character reference. The original file is unchanged; a cropped copy without
the bottom-right watermark is stored as `references/tilli.png` (600×850). The
character description in `characters.json` identifies Tilli as a young male
bard with dark brown skin, short black curly hair, a cheerful smile, an ornate
burgundy-purple gold-trimmed tunic, brown trousers/boots, and a wooden lute.
The three-panel `three_rows` plan uses seeds 4201, 4202, and 4203, English
scenes, and German dialog/captions.

An initial attempt with the old edit workflow and a 1440-pixel reference
encoding ran into CUDA OOM before writing a panel. Inspection of ComfyUI's
`TextEncodeQwenImage21` source showed that its returned latent follows the
reference aspect ratio. The workflow was corrected with an explicit
`EmptySD3LatentImage` node for panel width/height, and reference encoding was
capped at 512 pixels. ComfyUI's own validation of the filled corrected workflow
returned `VALID True` (`projects/tilli_test/logs/schema-validation.log`).
A small 368×176 verification render then succeeded in 50.19 seconds.

The final larger run used three real 1440×688 panels (990,720 pixels each),
20 sampler steps, seed values above, and the same Tilli reference:

| Panel | ComfyUI prompt time | Result |
|---|---:|---|
| `p01` | 374.81 s | valid PNG, visually checked |
| `p02` | 381.13 s | valid PNG, visually checked |
| `p03` | 383.16 s | valid PNG, visually checked |

Tilli, the lute, clothing, and tavern setting were recognizable in all three
images; no text was present in the generated panels. `comic compose` produced
`pages/01/page.png` (1800×2700 RGB, 5,569,340 bytes) with the German captions
and bubble tail, and `comic pdf` produced a valid one-page, 613,267-byte
`comic.pdf`. A final dry run reported all three panels `up to date`.
ComfyUI was stopped afterwards and the GPU returned to its desktop baseline.
The earlier OOM remains in the appended `comfy.log`; the final successful run
is recorded in `projects/tilli_test/logs/render-large.log`.

These are 20-step, approximately 1 MP smoke tests, not a repeated 50-step
production quality study. Repeated consistency, prompt-adherence, and
full multi-page production-build evaluation remain open.

## 10. Web arrangement editor (M6)

M6 adds `src/comic/web/` with a FastAPI backend and a static SVG/HTML/
JavaScript frontend. FastAPI and Uvicorn were added to `pyproject.toml` and
`uv.lock` after explicit approval. The editor reads and writes the existing
project JSON plans and calls the same composition and render functions as the
CLI; it has no database or second data store.

Start it for an existing project with:

```bash
uv run comic web <name> [--config config.toml]
```

The default `[web]` settings are `host = "127.0.0.1"` and `port = 8000`.
No browser is opened on the headless machine. From a laptop, create an SSH
tunnel and open `http://localhost:8000`:

```bash
ssh -L 8000:127.0.0.1:8000 user@server
```

Use `tmux` around the server command for long renders that must survive a
closed SSH session. Panel rendering calls `render_project()` with
`force=True`, so ComfyUI starts and stops with the same memory rules as the
CLI. Progress remains in `projects/<name>/logs/comfy.log`; `comic status
<name>` reports the file-based phase state. The web backend allows one render
at a time.

The editor supports layout changes, panel slot swaps, scene/shot/mood edits,
relative bubble dragging and coordinate fields, bubble text/type editing,
seed re-rolls, composition previews, and panel re-renders. Final prompts are
still assembled by `build_panel_specs()` from the JSON fields; the web UI does
not introduce a prompt override or pixel-based layout field.

`web.token` is optional for loopback use. A non-loopback `web.host` requires a
token and prints a warning at startup. When a token is set, every route,
including static files and images, requires it. The browser can use HTTP Basic
authentication with the token as password; API clients can use
`X-Comic-Token`, a Bearer token, or the `comic_token` cookie. Tokens are
compared with `secrets.compare_digest`. Image routes resolve symlinks and
reject paths outside the configured projects directory.

The API, authentication, path safety, JSON validation, composition, and CLI
render handoff are covered by `tests/test_web.py`. A real headless Uvicorn
smoke test also returned HTTP 200 for `/api/health`, `/api/state`, `/`, and
`/static/app.js`, and was stopped afterwards. A manual browser check of
pointer dragging and token login from a laptop is still required because the
server is headless.

## 11. Remaining verification points

The following items remain open and must be verified locally rather than
assumed:

- controlled Turing stability and VRAM testing at the production resolution
  and step count, including repeated runs;
- image-quality assessment and consistency beyond the single smoke-test prompt;
- repeated 50-step production-resolution reference/edit quality and
  character-consistency evaluation;
- investigation of the `invalid value encountered in cast` warning seen in the
  short ComfyUI runs, including checks for black images or NaN-like output;
- model-specific PyTorch/ComfyUI kernels on Turing;
- longer Strata reasoning, generation, and structured-output quality tests;
- RAM headroom during model loading and planning workloads (the smoke test had
  about 3.2 GiB available and no swap);
- CUDA model loading and flash-attention stability on Turing for the selected
  Strata engine;
- repeated full-resolution `--lowvram` runs, controlled VRAM peaks, image
  quality, and timing across prompts and resolutions;
- real planner retry behavior and multi-page consistency;
- a full-resolution multi-page build with the original 50-step workflow,
  controlled quality/performance measurements, and model-handoff checks;
- a manual laptop-browser check of web-editor dragging and token login;

The LLM and image model must remain sequential in every future test.
