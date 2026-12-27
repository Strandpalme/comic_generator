import json
from pathlib import Path
from typing import Any

import pytest

from comic.config import ComfyNodes, NodeMapping
from comic.workflow import (
    WorkflowValues,
    apply_workflow,
    load_workflow,
    workflow_digest,
)

WORKFLOW: dict[str, Any] = {
    "4": {
        "class_type": "CheckpointLoaderSimple",
        "inputs": {"ckpt_name": "qwen-image.safetensors"},
    },
    "6": {
        "class_type": "CLIPTextEncode",
        "inputs": {"text": "placeholder prompt", "clip": ["4", 0]},
    },
    "7": {
        "class_type": "CLIPTextEncode",
        "inputs": {"text": "placeholder negative", "clip": ["4", 0]},
    },
    "3": {
        "class_type": "KSampler",
        "inputs": {"seed": 0, "steps": 20, "model": ["4", 0]},
    },
    "5": {
        "class_type": "EmptyLatentImage",
        "inputs": {"width": 512, "height": 512, "batch_size": 1},
    },
    "9": {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "ComfyUI"},
    },
}

NODES = ComfyNodes(
    positive_prompt=NodeMapping(node="6", input="text"),
    negative_prompt=NodeMapping(node="7", input="text"),
    seed=NodeMapping(node="3", input="seed"),
    width=NodeMapping(node="5", input="width"),
    height=NodeMapping(node="5", input="height"),
    filename_prefix=NodeMapping(node="9", input="filename_prefix"),
)

VALUES = WorkflowValues(
    positive_prompt="a quiet room, shot: wide",
    negative_prompt="text, watermark",
    seed=482913,
    width=816,
    height=1232,
    filename_prefix="demo/pages/01/panels/p01",
)


def test_apply_workflow_replaces_all_values() -> None:
    result = apply_workflow(WORKFLOW, NODES, VALUES)

    assert result["6"]["inputs"]["text"] == "a quiet room, shot: wide"
    assert result["7"]["inputs"]["text"] == "text, watermark"
    assert result["3"]["inputs"]["seed"] == 482913
    assert result["5"]["inputs"]["width"] == 816
    assert result["5"]["inputs"]["height"] == 1232
    assert result["9"]["inputs"]["filename_prefix"] == "demo/pages/01/panels/p01"


def test_apply_workflow_leaves_other_nodes_untouched() -> None:
    result = apply_workflow(WORKFLOW, NODES, VALUES)

    assert result["4"] == WORKFLOW["4"]
    assert result["3"]["inputs"]["steps"] == 20


def test_apply_workflow_does_not_mutate_input() -> None:
    apply_workflow(WORKFLOW, NODES, VALUES)

    assert WORKFLOW["6"]["inputs"]["text"] == "placeholder prompt"
    assert WORKFLOW["3"]["inputs"]["seed"] == 0


def test_apply_workflow_without_negative_prompt() -> None:
    nodes = NODES.model_copy(update={"negative_prompt": None})
    values = VALUES.model_copy(update={"negative_prompt": None})

    result = apply_workflow(WORKFLOW, nodes, values)

    assert result["7"]["inputs"]["text"] == "placeholder negative"


def test_negative_prompt_without_mapping_raises() -> None:
    nodes = NODES.model_copy(update={"negative_prompt": None})

    with pytest.raises(ValueError, match="negative_prompt"):
        apply_workflow(WORKFLOW, nodes, VALUES)


def test_missing_node_raises() -> None:
    nodes = NODES.model_copy(
        update={"positive_prompt": NodeMapping(node="99", input="text")}
    )

    with pytest.raises(ValueError, match="no node '99'"):
        apply_workflow(WORKFLOW, nodes, VALUES)


def test_missing_input_raises() -> None:
    nodes = NODES.model_copy(update={"seed": NodeMapping(node="3", input="noise_seed")})

    with pytest.raises(ValueError, match="no input 'noise_seed'"):
        apply_workflow(WORKFLOW, nodes, VALUES)


def test_load_workflow(tmp_path: Path) -> None:
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(WORKFLOW), encoding="utf-8")

    assert load_workflow(path) == WORKFLOW


def test_workflow_digest_tracks_content_not_key_order() -> None:
    first = {"3": {"inputs": {"seed": 1}}, "6": {"inputs": {"text": "a"}}}
    reordered = {"6": {"inputs": {"text": "a"}}, "3": {"inputs": {"seed": 1}}}

    assert workflow_digest(first) == workflow_digest(reordered)
    assert workflow_digest(first) != workflow_digest(
        {"3": {"inputs": {"seed": 2}}, "6": {"inputs": {"text": "a"}}}
    )


def test_bundled_qwen_workflow_supports_config_mapping() -> None:
    path = Path(__file__).resolve().parents[1] / "workflows" / "qwen_image_t2i.json"
    workflow = load_workflow(path)

    result = apply_workflow(workflow, NODES, VALUES)

    assert result["6"]["inputs"]["text"] == VALUES.positive_prompt
    assert result["7"]["inputs"]["text"] == VALUES.negative_prompt
    assert result["3"]["inputs"]["seed"] == VALUES.seed
    assert result["5"]["inputs"]["width"] == VALUES.width
    assert result["5"]["inputs"]["height"] == VALUES.height
    assert result["9"]["inputs"]["filename_prefix"] == VALUES.filename_prefix
