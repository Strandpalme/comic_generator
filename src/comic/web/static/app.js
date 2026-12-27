"use strict";

const state = {
  data: null,
  page: null,
  layouts: [],
  selectedPanelId: null,
  dirty: false,
  busy: false,
};

const byId = (id) => document.getElementById(id);
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);

function svgElement(tag, attributes = {}) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) {
    element.setAttribute(key, String(value));
  }
  return element;
}

function setMessage(text, error = false) {
  const element = byId("message");
  element.textContent = text;
  element.classList.toggle("error", error);
}

function markDirty() {
  state.dirty = true;
  byId("dirty-indicator").textContent = "Unsaved changes";
}

function currentPanel() {
  if (!state.page) return null;
  return state.page.panels.find((panel) => panel.id === state.selectedPanelId) || null;
}

function currentLayout() {
  if (!state.page) return null;
  return state.layouts.find((layout) => layout.id === state.page.layout) || null;
}

function panelSpec(panelId) {
  return state.data?.panels.find((panel) => panel.id === panelId) || null;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch (_) {
      // Keep the HTTP status when the response is not JSON.
    }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

function setBusy(busy) {
  state.busy = busy;
  document.querySelectorAll("button, input, textarea, select").forEach((element) => {
    element.disabled = busy;
  });
  byId("connection-status").textContent = busy ? "Working…" : "Ready";
  if (!busy && state.page) renderInspector();
}

function updateComposedImage() {
  const image = byId("composed-image");
  const empty = byId("no-composed");
  const url = state.data?.page_image_url;
  if (url) {
    image.src = url;
    image.hidden = false;
    empty.hidden = true;
  } else {
    image.hidden = true;
    image.removeAttribute("src");
    empty.hidden = false;
  }
}

function populateLayouts() {
  const select = byId("layout-select");
  select.replaceChildren();
  for (const layout of state.layouts) {
    const option = document.createElement("option");
    option.value = layout.id;
    option.textContent = `${layout.id} (${layout.slots.length} slots)`;
    select.append(option);
  }
  select.value = state.page.layout;
}

function populatePanelSelect() {
  const select = byId("panel-select");
  select.replaceChildren();
  for (const panel of state.page.panels) {
    const option = document.createElement("option");
    option.value = panel.id;
    option.textContent = `${panel.id} (slot ${panel.slot})`;
    select.append(option);
  }
  if (state.selectedPanelId) select.value = state.selectedPanelId;
}

function updateSelectionClasses() {
  document.querySelectorAll("#page-svg .panel").forEach((group) => {
    group.classList.toggle("selected", group.getAttribute("data-panel-id") === state.selectedPanelId);
  });
}

function selectPanel(panelId) {
  state.selectedPanelId = panelId;
  byId("panel-select").value = panelId;
  updateSelectionClasses();
  renderInspector();
}

function measureContext() {
  const canvas = document.createElement("canvas");
  return canvas.getContext("2d");
}

const measure = measureContext();

function textWidth(text, fontSize) {
  measure.font = `${fontSize}px sans-serif`;
  return measure.measureText(text).width;
}

function wrapText(text, maxWidth, fontSize) {
  const lines = [];
  for (const paragraph of String(text || " ").split("\n")) {
    const words = paragraph.split(/\s+/).filter(Boolean);
    if (!words.length) {
      lines.push("");
      continue;
    }
    let line = "";
    for (const word of words) {
      const candidate = line ? `${line} ${word}` : word;
      if (line && textWidth(candidate, fontSize) > maxWidth) {
        lines.push(line);
        line = word;
      } else {
        line = candidate;
      }
    }
    if (line) lines.push(line);
  }
  return lines.length ? lines : [""];
}

function bubbleBox(panel, bubble, slot) {
  const project = state.data.project;
  const pageWidth = project.page_width;
  const pageHeight = project.page_height;
  const panelX = slot.x * pageWidth;
  const panelY = slot.y * pageHeight;
  const panelWidth = slot.width * pageWidth;
  const panelHeight = slot.height * pageHeight;
  const edge = Math.max(4, Math.min(24, Math.min(panelWidth, panelHeight) / 20));
  const padding = Math.max(4, Math.min(12, panelWidth / 20));
  const fontSize = Math.max(10, Math.min(32, Math.round(panelHeight * 0.04)));
  const maxWidth = Math.max(20, panelWidth - 2 * edge - 2 * padding);
  const lines = wrapText(bubble.text, maxWidth, fontSize);
  const width = Math.min(
    maxWidth,
    Math.max(1, Math.ceil(Math.max(...lines.map((line) => textWidth(line, fontSize)), 0) + 2 * padding)),
  );
  const lineHeight = fontSize * 1.2;
  const height = lineHeight * lines.length + 2 * padding;
  let x;
  let y;
  if (bubble.x !== null && bubble.y !== null && bubble.x !== undefined && bubble.y !== undefined) {
    x = panelX + bubble.x * panelWidth;
    y = panelY + bubble.y * panelHeight;
  } else {
    const anchor = bubble.anchor || "top-left";
    if (anchor === "top-center" || anchor === "center" || anchor === "bottom-center") {
      x = panelX + (panelWidth - width) / 2;
    } else if (anchor === "top-right" || anchor === "bottom-right") {
      x = panelX + panelWidth - width - edge;
    } else {
      x = panelX + edge;
    }
    if (anchor === "center") {
      y = panelY + (panelHeight - height) / 2;
    } else if (anchor.startsWith("bottom")) {
      y = panelY + panelHeight - height - edge;
    } else {
      y = panelY + edge;
    }
  }
  x = clamp(x, panelX, Math.max(panelX, panelX + panelWidth - width));
  y = clamp(y, panelY, Math.max(panelY, panelY + panelHeight - height));
  return { x, y, width, height, lines, fontSize, padding, panelX, panelY, panelWidth, panelHeight };
}

function addTail(group, bubble, box) {
  let targetX;
  let targetY;
  if (bubble.tail_x !== null && bubble.tail_y !== null && bubble.tail_x !== undefined && bubble.tail_y !== undefined) {
    targetX = box.panelX + bubble.tail_x * box.panelWidth;
    targetY = box.panelY + bubble.tail_y * box.panelHeight;
  } else {
    targetX = box.x + box.width / 2;
    const bottom = (bubble.anchor || "").startsWith("bottom") || (bubble.y || 0) > 0.5;
    targetY = bottom ? box.y - box.panelHeight * 0.08 : box.y + box.height + box.panelHeight * 0.08;
  }
  targetX = clamp(targetX, box.panelX, box.panelX + box.panelWidth - 1);
  targetY = clamp(targetY, box.panelY, box.panelY + box.panelHeight - 1);
  const baseX = box.width / 2;
  const baseY = targetY >= box.y + box.height ? box.height : 0;
  const halfWidth = Math.max(2, box.width / 10);
  const points = [
    `${baseX - halfWidth},${baseY}`,
    `${baseX + halfWidth},${baseY}`,
    `${targetX - box.x},${targetY - box.y}`,
  ].join(" ");
  group.append(svgElement("polygon", { class: "tail", points }));
}

function svgPoint(event) {
  const svg = byId("page-svg");
  const point = svg.createSVGPoint();
  point.x = event.clientX;
  point.y = event.clientY;
  const matrix = svg.getScreenCTM();
  return matrix ? point.matrixTransform(matrix.inverse()) : point;
}

function startBubbleDrag(event, panel, bubble, group, box) {
  event.preventDefault();
  event.stopPropagation();
  state.selectedPanelId = panel.id;
  byId("panel-select").value = panel.id;
  updateSelectionClasses();
  renderInspector();
  const start = svgPoint(event);
  const offsetX = start.x - box.x;
  const offsetY = start.y - box.y;
  let finished = false;

  const move = (moveEvent) => {
    const point = svgPoint(moveEvent);
    const x = clamp(
      point.x - offsetX,
      box.panelX,
      Math.max(box.panelX, box.panelX + box.panelWidth - box.width),
    );
    const y = clamp(
      point.y - offsetY,
      box.panelY,
      Math.max(box.panelY, box.panelY + box.panelHeight - box.height),
    );
    bubble.x = (x - box.panelX) / box.panelWidth;
    bubble.y = (y - box.panelY) / box.panelHeight;
    group.setAttribute("transform", `translate(${x} ${y})`);
    markDirty();
  };
  const up = () => {
    if (finished) return;
    finished = true;
    group.removeEventListener("pointermove", move);
    group.removeEventListener("pointerup", up);
    group.removeEventListener("pointercancel", up);
    renderSvg();
    renderInspector();
  };
  group.addEventListener("pointermove", move);
  group.addEventListener("pointerup", up);
  group.addEventListener("pointercancel", up);
  group.setPointerCapture(event.pointerId);
}

function renderBubble(parent, panel, slot, bubble, index) {
  const box = bubbleBox(panel, bubble, slot);
  const group = svgElement("g", {
    class: "bubble",
    "data-bubble-index": index,
    transform: `translate(${box.x} ${box.y})`,
  });
  if (bubble.type === "speech") addTail(group, bubble, box);
  if (bubble.type === "speech") {
    group.append(svgElement("ellipse", {
      cx: box.width / 2,
      cy: box.height / 2,
      rx: box.width / 2,
      ry: box.height / 2,
    }));
  } else {
    group.append(svgElement("rect", { width: box.width, height: box.height }));
  }
  box.lines.forEach((line, lineIndex) => {
    const text = svgElement("text", {
      x: box.padding,
      y: box.padding + box.fontSize * (lineIndex + 1),
      "font-size": box.fontSize,
    });
    text.textContent = line;
    group.append(text);
  });
  group.addEventListener("pointerdown", (event) => startBubbleDrag(event, panel, bubble, group, box));
  parent.append(group);
}

function renderSvg() {
  const svg = byId("page-svg");
  svg.replaceChildren();
  if (!state.page || !state.data) return;
  const project = state.data.project;
  svg.setAttribute("viewBox", `0 0 ${project.page_width} ${project.page_height}`);
  svg.append(svgElement("rect", { width: project.page_width, height: project.page_height, fill: "#fff" }));
  const layout = currentLayout();
  if (!layout) return;
  for (const panel of state.page.panels) {
    const slot = layout.slots[panel.slot];
    if (!slot) continue;
    const x = slot.x * project.page_width;
    const y = slot.y * project.page_height;
    const width = slot.width * project.page_width;
    const height = slot.height * project.page_height;
    const group = svgElement("g", {
      class: `panel${panel.id === state.selectedPanelId ? " selected" : ""}`,
      "data-panel-id": panel.id,
    });
    const spec = panelSpec(panel.id);
    if (spec?.image_url) {
      group.append(svgElement("image", {
        href: spec.image_url,
        x,
        y,
        width,
        height,
        preserveAspectRatio: "xMidYMid slice",
      }));
    } else {
      group.append(svgElement("rect", { x, y, width, height, fill: "#d5dce5" }));
      const label = svgElement("text", {
        x: x + width / 2,
        y: y + height / 2,
        fill: "#556",
        "font-size": Math.max(12, Math.min(28, width / 12)),
        "text-anchor": "middle",
      });
      label.textContent = `${panel.id}: not rendered`;
      group.append(label);
    }
    group.append(svgElement("rect", {
      class: "panel-border",
      x,
      y,
      width,
      height,
      fill: "none",
      stroke: "#111",
      "stroke-width": Math.max(2, project.page_width * 0.002),
    }));
    group.addEventListener("click", () => selectPanel(panel.id));
    panel.bubbles.forEach((bubble, index) => renderBubble(group, panel, slot, bubble, index));
    svg.append(group);
  }
}

function coordinateInput(panel, bubble, key, label) {
  const labelElement = document.createElement("label");
  labelElement.textContent = label;
  const input = document.createElement("input");
  input.type = "number";
  input.min = "0";
  input.max = "1";
  input.step = "0.01";
  input.value = bubble[key] ?? "";
  input.addEventListener("change", () => {
    const value = input.value === "" ? null : Number(input.value);
    const isTail = key.startsWith("tail_");
    if (value === null) {
      if (isTail) {
        bubble.tail_x = null;
        bubble.tail_y = null;
      } else {
        bubble.x = null;
        bubble.y = null;
      }
    } else {
      if (isTail && (bubble.tail_x === null || bubble.tail_y === null)) {
        bubble.tail_x = 0.5;
        bubble.tail_y = 0.5;
      }
      if (!isTail && (bubble.x === null || bubble.y === null)) {
        const layout = currentLayout();
        const slot = layout?.slots[panel.slot];
        if (slot) {
          const box = bubbleBox(panel, bubble, slot);
          bubble.x = (box.x - box.panelX) / box.panelWidth;
          bubble.y = (box.y - box.panelY) / box.panelHeight;
        } else {
          bubble.x = 0;
          bubble.y = 0;
        }
      }
      bubble[key] = value;
    }
    markDirty();
    renderSvg();
  });
  labelElement.append(input);
  return labelElement;
}

function renderBubbleEditors(panel) {
  const container = byId("bubble-list");
  container.replaceChildren();
  panel.bubbles.forEach((bubble, index) => {
    const editor = document.createElement("div");
    editor.className = "bubble-editor";
    const heading = document.createElement("strong");
    heading.textContent = `Bubble ${index + 1}`;
    editor.append(heading);

    const textLabel = document.createElement("label");
    textLabel.textContent = "Text";
    const text = document.createElement("textarea");
    text.rows = 2;
    text.value = bubble.text;
    text.addEventListener("input", () => {
      bubble.text = text.value;
      markDirty();
    });
    text.addEventListener("change", renderSvg);
    textLabel.append(text);
    editor.append(textLabel);

    const typeLabel = document.createElement("label");
    typeLabel.textContent = "Type";
    const type = document.createElement("select");
    for (const value of ["speech", "caption"]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      type.append(option);
    }
    type.value = bubble.type;
    type.addEventListener("change", () => {
      bubble.type = type.value;
      if (bubble.type === "speech" && !bubble.speaker) bubble.speaker = panel.id;
      markDirty();
      renderInspector();
      renderSvg();
    });
    typeLabel.append(type);
    editor.append(typeLabel);

    const speakerLabel = document.createElement("label");
    speakerLabel.textContent = "Speaker";
    const speaker = document.createElement("input");
    speaker.value = bubble.speaker || "";
    speaker.disabled = bubble.type !== "speech";
    speaker.addEventListener("input", () => {
      bubble.speaker = speaker.value;
      markDirty();
    });
    speakerLabel.append(speaker);
    editor.append(speakerLabel);

    const positions = document.createElement("div");
    positions.className = "position-grid";
    positions.append(
      coordinateInput(panel, bubble, "x", "x"),
      coordinateInput(panel, bubble, "y", "y"),
      coordinateInput(panel, bubble, "tail_x", "tail x"),
      coordinateInput(panel, bubble, "tail_y", "tail y"),
    );
    editor.append(positions);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete bubble";
    remove.addEventListener("click", () => {
      panel.bubbles.splice(index, 1);
      markDirty();
      renderInspector();
      renderSvg();
    });
    editor.append(remove);
    container.append(editor);
  });
}

function renderInspector() {
  const panel = currentPanel();
  const fields = byId("panel-fields");
  fields.querySelectorAll("input, textarea, button, select").forEach((element) => {
    element.disabled = !panel || state.busy;
  });
  byId("bubble-list").querySelectorAll("input, textarea, select, button").forEach((element) => {
    element.disabled = !panel || state.busy;
  });
  byId("add-bubble-button").disabled = !panel || state.busy;
  if (!panel) {
    byId("prompt-preview").textContent = "";
    byId("bubble-list").replaceChildren();
    return;
  }
  byId("panel-scene").value = panel.scene;
  byId("panel-shot").value = panel.shot;
  byId("panel-mood").value = panel.mood;
  byId("panel-seed").value = panel.seed;
  byId("panel-scene").oninput = (event) => { panel.scene = event.target.value; markDirty(); };
  byId("panel-shot").oninput = (event) => { panel.shot = event.target.value; markDirty(); };
  byId("panel-mood").oninput = (event) => { panel.mood = event.target.value; markDirty(); };
  byId("panel-seed").oninput = (event) => {
    const value = Number(event.target.value);
    if (Number.isInteger(value) && value >= 0) {
      panel.seed = value;
      markDirty();
    }
  };
  const spec = panelSpec(panel.id);
  byId("prompt-preview").textContent = spec?.prompt || "Save and reload to regenerate the prompt.";

  const swap = byId("swap-select");
  swap.replaceChildren();
  for (const other of state.page.panels) {
    if (other.id === panel.id) continue;
    const option = document.createElement("option");
    option.value = other.id;
    option.textContent = `${other.id} (slot ${other.slot})`;
    swap.append(option);
  }
  swap.disabled = state.page.panels.length < 2 || state.busy;
  byId("swap-button").disabled = state.page.panels.length < 2 || state.busy;
  renderBubbleEditors(panel);
  if (state.busy) {
    byId("bubble-list").querySelectorAll("input, textarea, select, button").forEach((element) => {
      element.disabled = true;
    });
  }
}

async function loadPage(number) {
  const data = await api(`/api/pages/${number}`);
  state.data = data;
  state.page = data.page;
  state.layouts = data.layouts;
  state.selectedPanelId = state.page.panels[0]?.id || null;
  state.dirty = false;
  byId("dirty-indicator").textContent = "";
  populateLayouts();
  populatePanelSelect();
  renderSvg();
  renderInspector();
  updateComposedImage();
}

async function loadState() {
  const data = await api("/api/state");
  state.layouts = data.layouts;
  byId("project-title").textContent = data.title || data.name;
  const select = byId("page-select");
  select.replaceChildren();
  for (const page of data.pages) {
    if (!page.planned) continue;
    const option = document.createElement("option");
    option.value = page.page;
    option.textContent = `Page ${page.page} (${page.panels_rendered}/${page.panels_total} rendered)`;
    select.append(option);
  }
  if (!select.options.length) {
    setMessage("This project has no planned pages yet.", true);
    byId("connection-status").textContent = "No pages";
    return;
  }
  await loadPage(Number(select.options[0].value));
  byId("connection-status").textContent = "Ready";
}

async function savePage() {
  if (!state.page || state.busy) return false;
  setBusy(true);
  try {
    await api(`/api/pages/${state.page.page}`, {
      method: "PUT",
      body: JSON.stringify(state.page),
    });
    const number = state.page.page;
    await loadPage(number);
    setMessage("Page JSON saved.");
    return true;
  } catch (error) {
    setMessage(error.message, true);
    return false;
  } finally {
    setBusy(false);
  }
}

async function composePreview() {
  if (state.dirty && !(await savePage())) return;
  if (state.busy) return;
  setBusy(true);
  try {
    const number = state.page.page;
    await api(`/api/pages/${number}/compose`, { method: "POST" });
    await loadPage(number);
    setMessage("Composed preview updated.");
  } catch (error) {
    setMessage(error.message, true);
  } finally {
    setBusy(false);
  }
}

async function renderCurrentPanel() {
  const panel = currentPanel();
  if (!panel) return;
  if (state.dirty && !(await savePage())) return;
  if (state.busy) return;
  setBusy(true);
  setMessage(`Rendering ${panel.id}…`);
  try {
    const number = state.page.page;
    await api(`/api/pages/${number}/panels/${panel.id}/render`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    await loadPage(number);
    setMessage(`Panel ${panel.id} rendered and composed.`);
  } catch (error) {
    setMessage(error.message, true);
  } finally {
    setBusy(false);
  }
}

byId("page-select").addEventListener("change", async (event) => {
  if (state.dirty && !window.confirm("Discard unsaved changes?")) {
    event.target.value = state.page.page;
    return;
  }
  try {
    await loadPage(Number(event.target.value));
    setMessage("Page loaded.");
  } catch (error) {
    setMessage(error.message, true);
  }
});
byId("panel-select").addEventListener("change", (event) => selectPanel(event.target.value));
byId("layout-select").addEventListener("change", (event) => {
  const layout = state.layouts.find((item) => item.id === event.target.value);
  if (!layout) return;
  if (state.page.panels.length > layout.slots.length) {
    setMessage(`Layout ${layout.id} has too few slots for this page.`, true);
    event.target.value = state.page.layout;
    return;
  }
  state.page.layout = layout.id;
  state.page.panels.forEach((panel, index) => { panel.slot = index; });
  markDirty();
  renderSvg();
  renderInspector();
});
byId("save-button").addEventListener("click", savePage);
byId("compose-button").addEventListener("click", composePreview);
byId("render-button").addEventListener("click", renderCurrentPanel);
byId("reroll-button").addEventListener("click", () => {
  const panel = currentPanel();
  if (!panel) return;
  const values = new Uint32Array(1);
  crypto.getRandomValues(values);
  panel.seed = values[0] % 2147483647;
  markDirty();
  renderInspector();
});
byId("swap-button").addEventListener("click", () => {
  const panel = currentPanel();
  const other = state.page.panels.find((item) => item.id === byId("swap-select").value);
  if (!panel || !other) return;
  [panel.slot, other.slot] = [other.slot, panel.slot];
  markDirty();
  renderSvg();
  renderInspector();
});
byId("add-bubble-button").addEventListener("click", () => {
  const panel = currentPanel();
  if (!panel) return;
  panel.bubbles.push({ type: "caption", text: "New caption", anchor: "top-left" });
  markDirty();
  renderInspector();
  renderSvg();
});

loadState().catch((error) => {
  byId("connection-status").textContent = "Error";
  setMessage(error.message, true);
});
