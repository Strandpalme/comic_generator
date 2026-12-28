# Comic Generator

Ein lokaler, offline Comic-Seiten-Generator. M0 stellt Datenmodelle,
das Laden der Konfiguration, Layout-Geometrie und Projektpfad-Helfer bereit. M1
ergänzt Pillow-basierte Seitensetzung mit Platzhalter-Panels und Dialog. M2
ergänzt ComfyUI-Panel-Rendering; M3 ergänzt LLM-Serververwaltung und
zweistufige Seitenplanung über llama-server oder Strata. M4 ergänzt die
End-to-End-`build`-Orchestrierung für eine oder mehrere Seiten. M5 ergänzt
optionale Story-Beats, Charakterreferenz-Rendering, Bubble-Schwänze und
PDF-Export. M6 ergänzt den optionalen lokalen Web-Arrangement-Editor; die CLI
bleibt die primäre Schnittstelle.

Die Installation der externen Komponenten (CUDA, llama.cpp, ComfyUI und
Modelle) ist in [docs/INSTALLATION.md](docs/INSTALLATION.md) dokumentiert.

## Entwicklung

Python 3.11 oder neuer und `uv` werden benötigt.

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Die aktuelle Testsuite umfasst **166 bestandene Tests**; Ruff sowie
Lockfile-/Diff-Prüfungen sind ebenfalls erfolgreich. GPU-Smoke-Tests sind
separat und für die Unit-Suite nicht erforderlich.

## Konfiguration

Kopiere `config.example.toml` nach `config.toml` und passe die lokalen Pfade
und Server-Einstellungen an. Setze `paths.projects_root` auf das Verzeichnis,
in dem deine Projekte liegen. Die lokale Konfiguration und das Verzeichnis
`projects/` werden von Git ignoriert.

`llama.server_type` wählt `llama` (Standard) oder `strata`. `model_name` ist
die optionale OpenAI-API-Kennung, und `server_cwd` kann optional das
Arbeitsverzeichnis des Servers setzen. Der Block `[planner]` konfiguriert
`reasoning_effort`, `temperature` und `max_tokens`; ein leeres
`reasoning_effort` verwendet den Server-Standard. Setze `defaults.font_path`
auf eine Unicode-Schrift, die die Dialogsprache des Projekts unterstützt.

## Seite planen

Erstelle ein Projekt mit:

```bash
uv run comic init <name> [--title T] [--language de] [--style S]
```

Dies schreibt `projects/<name>/project.json`, `characters.json` sowie die
Ordner `pages/` und `logs/`. Die Standardwerte für die Seitengröße stammen aus
`config.toml`. Optional schreibe `projects/<name>/story.md` mit der Synopsis
und fülle `characters.json`; ohne `story.md` werden Titel und Stil als
Synopsis verwendet.

Plane die erste noch nicht geplante Seite oder wähle eine ausdrücklich aus:

```bash
uv run comic plan <name> [--page N] [--force]
```

Der Planer führt separate 1b- (Layout und Slots) und 1c-LLM-Aufrufe
(Panel-Details) mit von Pydantic erzeugten JSON-Schemata aus. Er validiert
Antworten, wiederholt bei Validierungsfehlern bis zu zweimal mit
Fehlerrückmeldung und vergibt deterministische Panel-Seeds im Code.
Vorhandene Pläne werden ohne `--force` nicht überschrieben. Der LLM-Server
wird vom Befehl gestartet und beendet; starte ComfyUI nicht gleichzeitig.
Serverausgabe wird in `projects/<name>/logs/llm.log` und Rohantworten in
`projects/<name>/logs/plan-*.json` geschrieben. Bubble-Koordinaten bleiben
vom Planer ungesetzt; er verwendet Anker, damit die Kompositionslogik die
Geometrie kontrolliert.

### Optionale Story-Beats (M5)

Der dreistufige Planungsablauf kann vor dem Seiten-Skeleton (1b) und den
Panel-Details (1c) einen separaten Story-Beat (1a) erzeugen:

```bash
uv run comic beats <name> [--page N] [--force]
uv run comic plan <name> --from-beats
# Oder Beats beim Erstellen fehlender Seiten verwenden:
uv run comic build <name> --from-beats
```

Ein Beat wird als `projects/<name>/pages/NN/beat.json` gespeichert und von
späteren Planungsaufrufen wiederverwendet. Vorhandene Beats werden nur mit
`--force` ersetzt. Frühere geplante Seiten und verfügbare Beats liefern kurze
Kontextinformationen für folgende Seiten. Ohne `--from-beats` bleibt das
ursprüngliche zweistufige Verhalten erhalten.

## Seite komponieren

Nach der Planung (oder nach manuell erstellter `pages/NN/plan.json`) führe aus:

```bash
uv run comic compose <name> [--page N]
```

Vorhandene `pages/NN/panels/<id>.png`-Dateien werden verwendet, wenn sie
vorhanden sind. Fehlende Panelbilder werden durch textfreie Platzhalter
ersetzt. Die komponierte Seite wird als `pages/NN/page.png` geschrieben.
Bubbles unterstützen optionale relative `tail_x`- und `tail_y`-Koordinaten
(0..1 innerhalb des Panels), mit anchor-basiertem Fallback.

## Fortschritt prüfen

```bash
uv run comic status <name>
```

Zeigt, welche Seiten geplant sind, wie viele Panelbilder vorhanden sind und
welche Seiten komponiert sind. Nützlich über SSH/tmux, während lange Renders
laufen.

## Panels rendern

```bash
uv run comic render <name> [--page N] [--panel ID] [--seed S] [--force]
uv run comic render <name> --dry-run
```

`--dry-run` gibt den finalen Prompt und die Zielauflösung pro Panel aus,
ohne ComfyUI zu starten. Echte Renders starten headless ComfyUI, rendern
jedes fehlende Panel und stoppen den Server anschließend. Panels werden
übersprungen, wenn deren PNG und `.meta.json` bereits zu Prompt und Seed
passen (`--force` überschreibt dies). Benötigt werden `comfy.dir`, eine
Workflow-Datei im API-Format und das Mapping `[comfy.nodes]` in
`config.toml`. Die ComfyUI-Ausgabe wird in
`projects/<name>/logs/comfy.log` protokolliert.

### Charakterreferenzen (M5, optional)

Erzeuge eine Character Sheet pro Eintrag in `characters.json` mit dem
normalen Text-to-Image-Workflow:

```bash
uv run comic references <name> [--force]
```

Die Bilder und ihre Metadaten werden in `projects/<name>/references/`
abgelegt. Um sie für charakterkonsistentes Panel-Rendering zu verwenden,
setze einen API-Format-Edit-Workflow und dessen Node-Mapping in
`config.toml`:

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

Der mitgelieferte Edit-Workflow verwendet den Knoten
`TextEncodeQwenImage21` von ComfyUI und unterstützt bis zu 16 Referenzen. Sein expliziter
`EmptySD3LatentImage`-Knoten hält die Panel-Geometrie unabhängig vom
Seitenverhältnis des Referenzbildes; `reference_resolution_max` begrenzt die
Referenzkodierung (standardmäßig 512 für 8 GB VRAM). Panels mit Charakteren
benötigen ihre Referenzdateien und verwenden den Edit-Workflow; Panels ohne
Charaktere verwenden weiterhin den normalen Workflow. Referenzbilder und
deren Auflösung, Prompt, Negativprompt, Seed, Workflow-Inhalt und Hashes der
Referenzinhalte fließen in Resume-Prüfungen ein. Beim Erzeugen von Bildern
und Metadaten werden atomare Schreibzugriffe im selben Verzeichnis verwendet.
Bei leerem `reference_workflow` (Standard) bleibt das vorhandene
Text-to-Image-Rendering unverändert.

## Projekt bauen

```bash
uv run comic build <name> [--page N | --pages N] [--force] [--from-beats]
```

`build` plant fehlende Seiten, rendert die ausgewählten Panels und komponiert
die ausgewählten Seiten in dieser Reihenfolge. Ohne Optionen werden alle
vorhandenen Pläne gebaut, oder Seite 1, wenn kein Plan vorhanden ist.
`--page N` wählt eine Seite; `--pages N` wählt die nächsten N Seiten ab der
ersten ungeplanten Seite. Vorhandene Pläne werden wiederverwendet; `--force`
rendert Panels neu, ohne Pläne zu ersetzen.

Der LLM-Server wird beendet, bevor ComfyUI startet; ComfyUI wird vor der
Komposition beendet. Wenn alle ausgewählten Panels bereits aktuell sind,
wird ComfyUI nicht gestartet. Server- und Rohplanungslogs bleiben unter
`projects/<name>/logs/`; nutze `comic status <name>` zur Fortschrittsprüfung.

## PDF-Export (M5)

Nach dem Komponieren aller geplanten Seiten exportiere sie in Seitenreihenfolge:

```bash
uv run comic pdf <name> [--config config.toml]
```

Das Ergebnis ist `projects/<name>/comic.pdf`. Der Export schlägt fehl, wenn
eine geplante Seite kein komponiertes `page.png` hat, statt stillschweigend
ein unvollständiges Comic zu erzeugen. Der PDF-Writer verwendet Pillow und
fügt keine neue Abhängigkeit hinzu.

## Web-Arrangement-Editor (M6)

Der optionale lokale Editor bietet Seiten- und Panel-Vorschauen,
Layout-Wechsel, Panel-Slot-Tausch, Bubble-Text-/Typ-Bearbeitung, relatives
Bubble-Ziehen, Seed-Neuwürfel und Panel-Neurenderings. Er verwendet dieselben
JSON-Pläne und dieselben Funktionen `render_project()` und
`compose_project_page()` wie die CLI. Er bietet keine Story-Planung oder
Modellverwaltung.

Installiere die gesperrten Abhängigkeiten und starte den Editor für ein
vorhandenes Projekt:

```bash
uv sync
uv run comic web <name> [--config config.toml]
```

Die Standard-Bind-Adresse ist `127.0.0.1:8000`; auf dem Headless-Rechner wird
kein Browser geöffnet. Auf einem Laptop verwende einen SSH-Tunnel und öffne
anschließend `http://localhost:8000` im Browser des Laptops:

```bash
ssh -L 8000:127.0.0.1:8000 user@server
```

Starte den Server unter `tmux`, wenn lange Renders eine getrennte SSH-Sitzung
überstehen sollen. Panel-Renders verwenden weiterhin headless ComfyUI und
schreiben den Fortschritt in `projects/<name>/logs/comfy.log`; nutze
`comic status <name>` für den Phasenstatus. Es läuft nur ein Web-Render
gleichzeitig.

`[web]` in `config.toml` steuert `host`, `port` und `token`. Behalte den
Loopback-Standard für SSH-Tunnel. Eine Nicht-Loopback-Bindung erfordert
`web.token` und gibt eine Warnung beim Start aus. Mit Token verwendet der
Browser HTTP Basic Authentication mit dem Token als Passwort; API-Clients
können zusätzlich `X-Comic-Token`, ein Bearer-Token oder das
`comic_token`-Cookie senden. Jede Route, einschließlich statischer Dateien
und Bilder, erfordert das Token, wenn es konfiguriert ist.

## Projektstruktur

Das Paket `src/comic/` enthält den Anwendungscode. Die JSON-Dateien unter
`projects/<name>/` sind die Schnittstelle zwischen den Planungs-, Render- und
Kompositionsphasen. `llm_server.py` verwaltet den LLM-Subprozess,
`planner.py` implementiert die zwei Planungsschritte und optionale
Story-Beats, `references.py` erzeugt Character Sheets, `pdf.py` exportiert
komponierte Seiten, `build.py` orchestriert die End-to-End-Phasen, und
`prompts.py` setzt den finalen Bildprompt im Code zusammen:
Stil-Präfix + wörtliche Charakterbeschreibungen + `scene` + `shot` + `mood`,
plus einen Negativprompt zur Textvermeidung (generierte Bilder enthalten nie
Text).
