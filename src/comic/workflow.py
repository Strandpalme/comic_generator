"""Apply panel values to a ComfyUI API-format workflow JSON.

The workflow file is exported from the ComfyUI UI in API format. Only the
configured node inputs (see ``[comfy.nodes]`` in config.toml) are replaced;
everything else stays untouched. Node IDs are never hardcoded in code.
"""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from comic.config import ComfyNodes


class WorkflowValues(BaseModel):
    """Values the render phase injects into the workflow."""

    positive_prompt: str
    negative_prompt: str | None = None
    seed: int
    width: int
    height: int
    filename_prefix: str


def load_workflow(path: str | Path) -> dict[str, Any]:
    """Load a ComfyUI API-format workflow JSON from disk."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def apply_workflow(
    workflow: dict[str, Any],
    nodes: ComfyNodes,
    values: WorkflowValues,
) -> dict[str, Any]:
    """Return a copy of the workflow with the configured inputs replaced.

    Raises ValueError when a mapped node or input is missing, so that a
    wrong configuration fails loudly instead of rendering silently.
    """
    result = deepcopy(workflow)
    assignments: list[tuple[str, str, Any]] = [
        (
            nodes.positive_prompt.node,
            nodes.positive_prompt.input,
            values.positive_prompt,
        ),
        (nodes.seed.node, nodes.seed.input, values.seed),
        (nodes.width.node, nodes.width.input, values.width),
        (nodes.height.node, nodes.height.input, values.height),
        (
            nodes.filename_prefix.node,
            nodes.filename_prefix.input,
            values.filename_prefix,
        ),
    ]
    if values.negative_prompt is not None:
        if nodes.negative_prompt is None:
            raise ValueError(
                "workflow has no negative_prompt node mapping but a "
                "negative prompt was supplied"
            )
        assignments.append(
            (
                nodes.negative_prompt.node,
                nodes.negative_prompt.input,
                values.negative_prompt,
            )
        )

    for node_id, input_name, value in assignments:
        node = result.get(node_id)
        if not isinstance(node, dict):
            raise ValueError(f"workflow has no node {node_id!r}")
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            raise ValueError(f"node {node_id!r} has no 'inputs' object")
        if input_name not in inputs:
            raise ValueError(
                f"node {node_id!r} has no input {input_name!r}; check [comfy.nodes]"
            )
        inputs[input_name] = value
    return result
