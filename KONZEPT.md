# Comic-Generator – Konzept

Lokales Programm, das aus einer Story-Idee komplette Comicseiten erzeugt:
erst planen (LLM), dann Bilder generieren (Diffusionsmodell), dann zur Seite zusammensetzen.

## 1. Ziele und Nicht-Ziele

**Ziele**
- Läuft komplett lokal und offline auf 8 GB VRAM / 32 GB RAM.
- Zwei klar getrennte Phasen mit einer editierbaren JSON-Datei dazwischen.
- Einzelne Panels, Seiten oder Dialoge lassen sich ändern und neu erzeugen, ohne alles neu zu rechnen.
- Reproduzierbar: gleicher Plan + gleiche Seeds = gleiche Bilder.

**Nicht-Ziele (vorerst)**
- Keine Web-Oberfläche (zuerst CLI).
- Kein Training von LoRAs.
- Kein Text im generierten Bild: Sprechblasen und Schrift setzt der Code.

## 2. Modelle und Laufzeit

| Aufgabe | Modell | Laufzeit |
|---|---|---|
| Planung, Prompts, Dialog | Qwen4-35B-A3B (GGUF, Q4-Klasse) | `llama-server` (llama.cpp), OpenAI-kompatible API |
| Bildgenerierung | Qwen-Image-2.1 (GGUF, Start mit Q4_K_M) | ComfyUI headless + ComfyUI-GGUF, per HTTP-API |

Die beiden Modelle laufen **nie gleichzeitig**. Das Programm startet und beendet die Server selbst (`subprocess`).

**Speicherplan**
- LLM: Experten-Layer des MoE-Modells ins RAM auslagern (llama.cpp: `--n-cpu-moe` bzw. `-ot`), Attention und Shared-Layer auf die GPU. Optimalen Wert experimentell bestimmen.
- Bildmodell: GGUF-Diffusionsmodell auf der GPU, Textencoder (groß, wird pro Prompt nur einmal gebraucht) im RAM. Bei Out-of-Memory ComfyUI mit `--lowvram` starten.

**Hardware und System (Nutzer):** RTX 2080 Super (Turing, 8 GB, Compute Capability 7.5), Arch Linux.
- Turing hat keine native bf16- und keine FP8-Beschleunigung. GGUF ist deshalb eine gute Wahl, weil die Gewichte zur Laufzeit entpackt werden. FP8- oder int8-"convrot"-Varianten bringen auf dieser Karte keinen Vorteil. Rechenpräzision für das Bildmodell zuerst mit fp16 testen und auf schwarze Bilder oder NaN achten; falls das auftritt, fp32 für betroffene Teile ausprobieren.
- Manche neueren Beschleuniger (z. B. bestimmte Attention-Kernels) setzen neuere GPUs voraus. Nicht annehmen, dass sie auf Turing laufen, sondern testen.
- Arch: CUDA über das Paket `cuda`, llama.cpp mit CUDA selbst bauen (`-DGGML_CUDA=ON`) oder ein CUDA-Paket aus dem AUR nutzen. ComfyUI in einer eigenen venv (`uv`), PyTorch mit passendem CUDA-Build. Der Nutzer entscheidet, welcher Weg es wird.

## 3. Pipeline

```
 Idee / Synopsis
      |
 [Phase 1: PLAN]  llama-server
   1a Story-Beats pro Seite
   1b Seitenplan: Layout-Template + Panel-Liste
   1c Panel-Details: Szene, Kamera, Charaktere, Dialog
      |
 pages/NN/plan.json   <- von Hand editierbar
      |
 [Phase 2: RENDER]  ComfyUI
   pro Panel: finaler Prompt -> Bild (ohne Text)
      |
 pages/NN/panels/*.png
      |
 [Phase 3: COMPOSE]  Pillow
   Panels in Layout, Rahmen, Sprechblasen, Texte
      |
 pages/NN/page.png  (+ optional PDF des ganzen Heftes)
```

## 4. Projektstruktur auf der Platte

```
projects/<name>/
  project.json          # Titel, Stil, Seitenformat, Sprache
  characters.json       # feste Charakterbeschreibungen
  story.md              # Synopsis des Nutzers
  pages/
    01/
      plan.json         # Ergebnis von Phase 1
      panels/
        p01.png  p02.png ...
        p01.meta.json   # genutzter Prompt, Seed, Modell, Zeit
      page.png          # Ergebnis von Phase 3
```

## 5. Datenmodell (Kern)

`plan.json` einer Seite:

```json
{
  "page": 1,
  "layout": "three_rows",
  "beat": "Mira entdeckt die verlassene Station.",
  "panels": [
    {
      "id": "p01",
      "slot": 0,
      "scene": "Wide establishing shot of an abandoned orbital station drifting above a gas giant",
      "shot": "wide",
      "characters": [],
      "mood": "eerie, quiet",
      "seed": 482913,
      "bubbles": [
        { "type": "caption", "text": "Drei Jahre ohne Signal.", "anchor": "top-left" }
      ]
    },
    {
      "id": "p02",
      "slot": 1,
      "scene": "Mira floats in front of a cracked airlock door, flashlight in hand",
      "shot": "medium",
      "characters": ["mira"],
      "mood": "tense",
      "seed": 119204,
      "bubbles": [
        { "type": "speech", "speaker": "mira", "text": "Da ist noch Strom.", "anchor": "top-right" }
      ]
    }
  ]
}
```

Wichtige Regeln:
- **Layout-Templates statt Pixelkoordinaten.** Das LLM wählt nur eine Template-ID (`full_splash`, `two_rows`, `three_rows`, `grid_2x2`, `one_plus_two`, ...). Slot-Rechtecke und Seitenverhältnisse stehen im Code (`layouts.py`).
- **Bildprompt und Dialog sind getrennt.** Dialog fließt nie in den Bildprompt.
- **Der finale Bildprompt wird vom Code gebaut**, nicht vom LLM:
  `style_prefix + Charakterbeschreibungen (wörtlich aus characters.json) + scene + shot + mood`.
  Das ist die wichtigste Maßnahme für Figuren-Konsistenz.

## 6. Phase 1 – Planung

- Aufruf über die OpenAI-kompatible API von `llama-server`, Antworten erzwungen per JSON-Schema (aus den Pydantic-Modellen erzeugt).
- Drei Schritte statt eines Riesenprompts (1a, 1b, 1c). Zwischenergebnisse werden gespeichert.
- Nach jeder Antwort: Validierung gegen Pydantic. Bei Fehler bis zu 2 Wiederholungen mit der Fehlermeldung im Prompt.
- Reasoning/Thinking des Modells ist per Konfiguration ein- und ausschaltbar (für 1a an, für 1c eher aus).
- Planungssprache und Dialogsprache sind konfigurierbar (z. B. Dialog Deutsch). Die `scene`-Felder sind immer Englisch, weil das Bildmodell damit am besten umgeht.
- Kontext für jede Seite: Synopsis + Charakterdatei + Kurzzusammenfassung der bisherigen Seiten (nicht der Volltext).

## 7. Phase 2 – Rendern

- Ein ComfyUI-Workflow wird einmal in der Oberfläche gebaut und im **API-Format** als `workflows/qwen_image_t2i.json` gespeichert. Der Code ersetzt darin nur Platzhalter-Nodes: Prompt, Negativ-Prompt (falls genutzt), Seed, Breite, Höhe, Dateiname.
- Auflösung pro Panel: aus dem Seitenverhältnis des Slots berechnet, auf ca. 1 Megapixel begrenzt und auf Vielfache von 16 gerundet. Dann beim Composen skalieren. Optionaler Upscale-Schritt später.
- Ablauf: ComfyUI starten, Health-Check, Panels nacheinander einreihen, auf Ergebnis warten (Polling oder WebSocket), PNG und `meta.json` speichern, ComfyUI beenden.
- **Resume:** Existiert ein Panel-PNG mit passender Meta (Prompt und Seed identisch), wird es übersprungen. `--force` erzwingt Neurendern.
- **Gezieltes Neurendern:** `render --page 3 --panel p02 --seed 7` ändert nur dieses Panel.

## 8. Phase 3 – Zusammensetzen

- Seitengröße aus `project.json` (Default 1800×2700 px, also 2:3).
- Rand, Gutter, Rahmenstärke aus dem Layout-Template.
- Panels per Cover-Crop in die Slots, Rahmen darüber.
- Sprechblasen und Captions mit Pillow: Textumbruch nach verfügbarer Breite, Schriftart konfigurierbar (Comic-Font als Datei ins Projekt legen), Blase als Ellipse bzw. Rechteck, Schwanz Richtung Sprecher (anfangs grob über `anchor`).
- Ausgabe: `page.png`, später PDF des gesamten Heftes.

## 9. Konsistenz der Figuren (Stufen)

1. **Stufe 1 (MVP):** feste Textbeschreibung pro Figur im Prompt, konstanter Stil-Prefix, feste Seeds pro Panel.
2. **Stufe 2:** Referenzbild pro Figur (Character-Sheet), erzeugt mit Qwen-Image-2.1; Panels über den Edit-Workflow des Modells mit Referenz erzeugen.
3. **Stufe 3 (optional):** LoRA-Unterstützung im Workflow.

## 10. CLI

```
comic init <name>
comic plan   <name> [--page N] [--from-beats]
comic render <name> [--page N] [--panel ID] [--seed S] [--force]
comic compose <name> [--page N]
comic build  <name>        # plan + render + compose für alle fehlenden Teile
comic status <name>        # Fortschritt: geplant / gerendert / zusammengesetzt
comic web    <name>        # Web-Editor starten (ab M6)
```

## 11. Konfiguration (`config.toml`)

Alle Pfade (llama-server-Binary, GGUF-Dateien, ComfyUI-Ordner), Ports, GPU-Layer, `n_cpu_moe`, Kontextgröße, Workflow-Datei, Schriftart und Seitenformat stehen dort. Im Code gibt es keine fest eingebauten Pfade.

## 12. Meilensteine

1. **M0 Skelett:** Projektstruktur, Pydantic-Schema, Layout-Templates, Config-Loader, Tests für Layout-Geometrie.
2. **M1 Compose zuerst:** Seite aus Platzhalter-Bildern und Dummy-Dialogen zusammensetzen (kein KI-Teil nötig).
3. **M2 Render:** ComfyUI-Client plus Prozessmanagement, ein Panel aus einem Prompt erzeugen.
4. **M3 Plan:** llama-server-Client mit JSON-Schema, Phase 1b/1c für eine Seite.
5. **M4 Ende-zu-Ende:** `comic build` für eine Seite, dann für mehrere Seiten mit Seitenübergängen.
6. **M5 Qualität:** Beats (1a), Konsistenz Stufe 2, Bubble-Schwänze, PDF-Export.
7. **M6 Web-Editor (optional):** Abschnitt 12a. Erst Compose-Vorschau und Bubble-Editor, danach Panel-Neurendern.

## 12a. Optionale Weboberfläche zum Arrangieren (nach M4)

Die CLI bleibt der Hauptweg. Die Weboberfläche ist ein dünner Editor für das, was in der Kommandozeile unbequem ist: räumliche Entscheidungen.

**Was sie kann (Umfang bewusst klein):**
- Seitenvorschau (`page.png`) und Panel-Übersicht einer Seite.
- Layout-Template wechseln, Panels zwischen Slots tauschen.
- Sprechblasen per Drag and Drop verschieben, Text bearbeiten, Blasentyp ändern.
- Pro Panel: Prompt ansehen und ändern, Seed neu würfeln, "neu rendern" auslösen.
- Live-Vorschau der Komposition (nur Phase 3, braucht keine GPU).

**Was sie nicht kann:** Geschichten planen, Modelle verwalten, Batch-Läufe steuern. Das bleibt CLI.

**Technik:**
- Kleines Backend mit FastAPI, statisches Frontend (HTML, JS, Canvas oder SVG), keine Build-Toolchain.
- Läuft nur lokal (`127.0.0.1`).
- Das Backend ruft dieselben Funktionen auf wie die CLI und liest und schreibt nur die JSON-Dateien aus Abschnitt 4. Es gibt keine zweite Datenhaltung. Dadurch kann man jederzeit zwischen CLI und Web wechseln.
- Neurendern aus der Oberfläche startet ComfyUI bei Bedarf und beendet es danach, mit denselben Speicherregeln wie in der CLI. Während ein Render läuft, ist die Oberfläche für Rendern gesperrt (ein Job zur Zeit).
- Voraussetzung dafür: Bubble-Positionen werden im Plan als relative Koordinaten (0 bis 1 im Panel) gespeichert, nicht nur als Textanker. Das Schema sollte das von Anfang an vorsehen (`x`, `y`, optional `tail_x`, `tail_y`).

### Betrieb: Rechner A rechnet, Rechner B bedient

Der Rechenrechner (A) läuft ohne Desktop, nur mit Kommandozeile. Bedient wird von Rechner B aus.

- **CLI:** per SSH auf A, lange Läufe in `tmux`. `comic status <name>` zeigt den Fortschritt; Logs liegen in `projects/<name>/logs/`.
- **Web-Editor:** läuft auf A, Standard-Bindung `127.0.0.1`. Von B aus per SSH-Tunnel erreichen (`ssh -L 8000:127.0.0.1:8000 user@A`) und dann `http://localhost:8000` im Browser auf B öffnen. Das ist der einfachste und sicherste Weg, weil nichts im Netz offen ist und keine Anmeldung nötig ist.
- **Alternative:** Bindung an die LAN-Adresse von A, dann mit Token-Schutz (`web.token`). Nur im vertrauenswürdigen Heimnetz verwenden, nicht im Internet.
- **Nutzen für A:** kein Browser und kein Desktop auf dem Rechenrechner. Das spart RAM und auch etwas VRAM, weil keine Desktopsitzung die GPU mitbenutzt.
- **ComfyUI:** läuft auf A ohne Browser. Wenn du den Workflow einmal bauen oder ändern willst, startest du ComfyUI auf A mit `--listen` bzw. per SSH-Tunnel (Port 8188) und bedienst es im Browser von B.

Hinweis: ComfyUI hat selbst eine Weboberfläche. Die nutzt du weiterhin, um den Workflow einmal zu bauen und zu testen. Für den Comic-Ablauf ist sie aber nicht gedacht.

## 13. Offene Punkte (vor der Umsetzung prüfen, nicht raten)

- Exakte llama.cpp-Flags für Expert-Offloading und für das Ein-/Ausschalten von Thinking beim Qwen4-Chat-Template in der installierten Version.
- Welcher ComfyUI-GGUF-Node-Fork Qwen-Image-2.1 unterstützt und wie der Loader-Node heißt.
- Welche Textencoder-Datei zum gewählten Modell gehört und wohin sie kommt.
- Reale VRAM-Spitzen bei 1 MP mit Q4_K_M, dann entscheiden, ob Q5/Q6 möglich ist.
- Läuft Qwen-Image-2.1 (GGUF) auf Turing stabil in fp16, oder gibt es schwarze Bilder/NaN? Wenn ja, welche Einstellung behebt das?
- Reale Geschwindigkeit pro Panel auf der RTX 2080 Super (bei ca. 1 MP). Davon hängt ab, ob Schritte-Zahl oder Auflösung gesenkt werden müssen.
- Ob llama.cpp mit CUDA auf dieser Karte Flash-Attention nutzen kann und ob das beim gewählten Quant stabil läuft.
