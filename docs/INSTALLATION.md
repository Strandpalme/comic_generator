# Installations-Anleitung und Checkliste

Schritt-für-Schritt-Anleitung für den Zielrechner: **Arch Linux, NVIDIA RTX 2080 Super
(Turing, 8 GB VRAM, Compute Capability 7.5), headless**. Alle Schritte sind für
`pacman`/`uv` geschrieben.

Wichtigste Regel der Pipeline: **LLM und Bildmodell laufen nie gleichzeitig.**
Dieses Tool startet und beendet `llama-server` und ComfyUI selbst per `subprocess`.

Alle mit ⚠️ markierten Punkte sind **nicht verifiziert** und müssen auf dem
Zielrechner geprüft werden (siehe Abschnitt „Offene Punkte" am Ende).

## Checkliste (Überblick)

1. ☐ NVIDIA-Treiber + CUDA installieren
2. ☐ Build-Tools installieren (für llama.cpp)
3. ☐ llama.cpp mit CUDA bauen → `llama-server` verfügbar
4. ☐ llama.cpp-Flags verifizieren (`--n-cpu-moe`/`-ot`, Thinking-Steuerung)
5. ☐ ComfyUI in eigener venv (`uv`) installieren
6. ☐ ComfyUI-GGUF im **leejet-Fork** als Custom Node installieren
7. ☐ Modelle laden: Qwen-Image-2.1 GGUF + Textencoder + VAE (+ LLM-GGUF)
8. ☐ Beispiel-Workflow importieren, 1 Testbild erzeugen
9. ☐ Workflow im **API-Format** exportieren → `workflows/qwen_image_t2i.json`
10. ☐ Node-IDs ermitteln und in `config.toml` → `[comfy.nodes]` eintragen
11. ☐ `config.toml` komplett ausfüllen
12. ☐ Smoke-Test: `comic render --dry-run`, dann 1 Panel echt rendern
13. ☐ Turing-Verifikation: fp16/bf16-Verhalten, VRAM-Spitze, Zeit pro Panel

---

## 1. Treiber + CUDA

```bash
sudo pacman -Syu nvidia nvidia-utils cuda
```

Gegebenenfalls neu starten, dann prüfen:

```bash
nvidia-smi          # muss die RTX 2080 Super zeigen
nvcc --version      # CUDA-Toolkit
```

⚠️ *Nicht verifiziert:* Ob die aktuelle Arch-`cuda`-Version ohne Einschränkung
für sm_75 (Turing) baut. Für ComfyUI wird faktisch nur das PyTorch-Wheel
(Schritt 5) benötigt, nicht das volle Toolkit; das Toolkit wird für den
llama.cpp-Build (Schritt 3) gebraucht.

## 2. Build-Tools

```bash
sudo pacman -S --needed git cmake base-devel
```

## 3. llama.cpp mit CUDA (Phase 1: Planung)

Zwei Wege — Entscheidung beim Betreiber:

**A) Selbst bauen (empfohlen, weil die Flags dann direkt prüfbar sind):**

```bash
git clone https://github.com/ggml-org/llama.cpp
cd llama.cpp
cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=75
cmake --build build --config Release -j
```

Das Binary liegt unter `build/bin/llama-server`.

**B) AUR-Paket:** Aktuellen Paketnamen mit `yay -Ss llama.cpp` bzw. auf
archlinux.org/packages prüfen; bewusst kein Paketname hier fixiert, weil der
Paketstand nicht garantiert werden kann.

**Danach die offenen Flags verifizieren (nicht raten):**

```bash
llama-server --help | grep -iE "moe|cpu-moe|-ot"
llama-server --help | grep -iE "thinking|reasoning|chat-template"
```

Damit geklärt: Exakt-Flag für MoE-Expert-Offloading (`--n-cpu-moe` vs. `-ot`)
und das Ein-/Ausschalten von Thinking im Qwen4-Chat-Template.

## 4. ComfyUI in eigener venv

```bash
git clone https://github.com/comfyanonymous/ComfyUI ~/ComfyUI
cd ~/ComfyUI
uv venv .venv
source .venv/bin/activate
uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
uv pip install -r requirements.txt
```

⚠️ *Nicht verifiziert:* Ob `cu126` die richtige Wheel-Variante ist. Prüfen mit:

```bash
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Ausgabe muss `True` und die RTX 2080 Super sein.

## 5. ComfyUI-GGUF: leejet-Fork (wichtig!)

```bash
cd ~/ComfyUI/custom_nodes
git clone https://github.com/leejet/ComfyUI-GGUF
cd ComfyUI-GGUF
uv pip install -r requirements.txt
```

**Nicht** den `city96`-Fork nehmen: Der kennt die `qwen_image21`-Architektur
nicht und wirft `Unexpected architecture type in GGUF file`. Die Modell-Card
von leejet weist ausdrücklich auf den eigenen Fork hin; `city96` ist nach
Angaben nicht mehr aktiv gepflegt.

Der Loader-Node im Fork heißt `UnetLoaderGGUF` (im Workflow-Editor per
Doppelklick auf den Node gegenprüfen).

## 6. Modelle

**Bildmodell (aus `leejet/Qwen-Image-2.1-GGUF` auf Hugging Face):**

| Datei | Größe (ca.) | Hinweis |
|---|---|---|
| `qwen_image_2.1-Q4_K.gguf` | ~4,2 GB | **Empfohlener Startpunkt für 8 GB VRAM** |
| `qwen_image_2.1-Q5_0.gguf` | ~5,1 GB | Kandidat, falls VRAM-Spitze es zulässt |
| `qwen_image_2.1-Q8_0.gguf` | ~7,7 GB | Zu groß zusammen mit Textencoder/VAE |

Zielordner: `~/ComfyUI/models/diffusion_models/`

**Textencoder + VAE (aus `Comfy-Org/Qwen-Image-2.1` auf Hugging Face):**

| Datei | Unterordner | Zielordner |
|---|---|---|
| `qwen3vl_8b_fp8_scaled.safetensors` | `text_encoders/` | `~/ComfyUI/models/text_encoders/` |
| `qwen_image_2.1_vae_bf16.safetensors` | `vae/` | `~/ComfyUI/models/vae/` |

Diese Dateinamen stammen aus dem von leejet mitgelieferten Beispiel-Workflow
(dieselben Dateien sind in den Modell-Metadaten der Nodes hinterlegt).

**Turing-Warnungen (AGENTS.md: nicht annehmen, testen):**

- Der Textencoder ist eine **fp8**-Datei. Turing hat keine native fp8-
  Beschleunigung. Das Konzept lagert den Textencoder in den RAM und nutzt ihn
  pro Prompt nur einmal — ob er trotzdem startet, ist ein Testpunkt. Das
  Repo listet alternativ `qwen3vl_8b_int8_convrot.safetensors` als Variante.
- Die VAE ist **bf16**. Turing kann bf16 nur emulieren. Falls VAE-Decode
  langsam oder fehlerhaft ist, nach einer fp16-VAE-Variante schauen.

**LLM (Phase 1):** Qwen4-35B-A3B GGUF (Q4-Klasse) z. B. nach `~/models/`;
der Pfad kommt in `config.toml` → `llama.model_path`.

## 7. Workflow bauen + API-Export (headless via SSH-Tunnel)

Auf dem Rechenrechner (headless) starten, am Client-Rechner im Browser öffnen:

```bash
# auf dem Server:
cd ~/ComfyUI && .venv/bin/python main.py --port 8188
# auf dem Client:
ssh -L 8188:127.0.0.1:8188 user@server
# dann im Browser: http://localhost:8188
```

1. Das mitgelieferte Beispiel-Workflow `qwen_image_2_1_t2i_gguf.json` (aus dem
   leejet-Repo) im UI importieren.
2. Einmal testen (erzeugt z. B. „a lovely cat holding a sign").
3. Dann über **Export (API)** als `workflows/qwen_image_t2i.json` in das Repo
   legen.

Der Beispiel-Workflow nutzt folgende Nodes (im API-Export an diesen
`class_type`-Namen erkennen):

| Node | `class_type` | Zweck |
|---|---|---|
| UNet-Loader | `UnetLoaderGGUF` | Qwen-Image-2.1 GGUF |
| Prompt | `TextEncodeQwenImage21` | positiver **und** negativer Prompt in einem Node |
| CLIP-Loader | `CLIPLoader` | Textencoder (Typ `qwen_image`) |
| VAE-Loader | `VAELoader` | `qwen_image_2.1_vae_bf16.safetensors` |
| Latent | `EmptyLatentImage` | Breite/Höhe |
| Sampler | `KSampler` | Seed (Steps 25, cfg 1, euler/simple im Beispiel) |
| Saving | `SaveImageAdvanced` | Ausgabe-Dateiname |

## 8. Node-IDs ermitteln → `[comfy.nodes]`

In der exportierten **API-JSON** die Nodes per `class_type` finden; die
JSON-Schlüssel sind die Node-IDs. Mapping in `config.toml`:

```toml
[comfy.nodes]
positive_prompt = { node = "<id von TextEncodeQwenImage21>", input = "prompt" }
negative_prompt = { node = "<id von TextEncodeQwenImage21>", input = "negative_prompt" }
seed            = { node = "<id von KSampler>",              input = "seed" }
width           = { node = "<id von EmptyLatentImage>",      input = "width" }
height          = { node = "<id von EmptyLatentImage>",      input = "height" }
filename_prefix = { node = "<id von SaveImageAdvanced>",     input = "filename_prefix" }
```

Die Render-Engine (`src/comic/workflow.py`) ersetzt nur diese Eingaben und
gibt sonst klare Fehler, wenn eine ID falsch ist — niemals hardcodierte
Node-IDs im Code.

⚠️ *Offener Punkt:* `TextEncodeQwenImage21` hat zusätzlich ein
`resolution`-Widget (Default 1024). Beim echten Test prüfen, ob dieses Widget
die Latent-Größe überschreibt oder ob `EmptyLatentImage` gewinnt.

## 9. `config.toml`

```bash
cp config.example.toml config.toml
```

Auszufüllen:

- `paths.projects_root` — Projektordner
- `llama.server_binary` — Pfad zum `llama-server`-Binary (Schritt 3)
- `llama.model_path` — Pfad zum Qwen4-35B-A3B GGUF
- `llama.n_gpu_layers`, `llama.n_cpu_moe`, `llama.ctx_size` — Experimentierwerte
- `comfy.dir` — `~/ComfyUI` (Tilde im Code expandieren oder absoluten Pfad angeben)
- `comfy.python` — `~/ComfyUI/.venv/bin/python` (Interpreter der ComfyUI-venv)
- `comfy.workflow` — `workflows/qwen_image_t2i.json`
- `comfy.extra_args` — z. B. `["--lowvram"]` bei Out-of-Memory
- `[comfy.nodes]` — aus Schritt 8
- `defaults.font_path` — Comic-Font-Datei (ins Projekt oder Repo legen)
- `defaults.render_max_pixels` / `render_multiple` — Defaults (1 MP / 16 px) i. d. R. belassen

## 10. Smoke-Test

```bash
uv run comic init testcomic
# plan.json anlegen (der Plan-Befehl 'comic plan' kommt mit M3 noch;
# Vorlage: tests/test_render.py::_project_page oder KONZEPT.md Abschnitt 5)
uv run comic render testcomic --dry-run     # Prompts + Größen prüfen, keine GPU
uv run comic render testcomic --panel p01   # echtes Rendern eines Panels
```

Beim echten Rendern startet das Tool ComfyUI selbst, rendert die Panels und
beendet den Server wieder. Das ComfyUI-Log liegt unter
`projects/testcomic/logs/comfy.log`. Panels mit passender `.meta.json`
(gleicher Prompt + Seed) werden übersprungen; `--force` erzwingt das
Neurendern.

## 11. Turing-Verifikation (offene Punkte aus KONZEPT.md Abschnitt 13)

- **fp16/bf16 stabil?** Erzeugtes Bild öffnen: schwarz oder NaN? Falls ja,
  betroffene Teile in ComfyUI auf fp32 umstellen und erneut testen.
- **VRAM-Spitze bei ~1 MP:** `nvidia-smi -l 1` parallel zum Render laufen
  lassen; erst danach entscheiden, ob Q5_0 statt Q4_K möglich ist.
- **Zeit pro Panel messen:** Davon hängt ab, ob Schritte-Zahl oder Auflösung
  gesenkt werden müssen.
- **Textencoder fp8 auf Turing:** Startet der `CLIPLoader` mit der fp8-Datei,
  oder braucht es die `int8_convrot`-Variante?
- **LLM:** `llama-server` manuell starten und mit einem kurzen Chat-Test die
  Flags aus Schritt 3 gegenprüfen.
- **Flash-Attention:** Ob llama.cpp (CUDA-Build) auf dieser Karte Flash
  Attention für das gewählte Quant stabil nutzen kann — ebenfalls erst im
  Test klären.

---

## Offene Punkte (bewusst nicht verifiziert)

- Exakte llama.cpp-Flags für Expert-Offloading und Thinking-Steuerung in der
  installierten Version (Schritt 3 löst das).
- Ob `city96`-GGUF irgendwann `qwen_image21` unterstützt — aktuell: nein,
  leejet-Fork verwenden.
- Reale VRAM-Spitzen und Geschwindigkeit auf der RTX 2080 Super.
- Stabilität von fp8-Textencoder und bf16-VAE auf Turing.
- Aktualität des leejet-Forks zum Zeitpunkt der Installation (GitHub-Commits
  unter github.com/leejet/ComfyUI-GGUF prüfen).
