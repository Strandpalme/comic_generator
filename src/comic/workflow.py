"""Apply panel values to a ComfyUI API-format workflow JSON.

The workflow file is exported from the ComfyUI UI in API format. Only the
configured node inputs (see ``[comfy.nodes]`` in config.toml) are replaced;
everything else stays untouched. Node IDs are never hardcoded in code.
"""

import hashlib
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
    reference_images: tuple[str, ...] = ()
    reference_resolution: int | None = None


def load_workflow(path: str | Path) -> dict[str, Any]:
    """Load a ComfyUI API-format workflow JSON from disk."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def workflow_digest(workflow: dict[str, Any]) -> str:
    """Return a stable hash of a workflow's semantic JSON content."""
    encoded = json.dumps(
        workflow, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
        (
            nodes.filename_prefix.node,
            nodes.filename_prefix.input,
            values.filename_prefix,
        ),
    ]
    if nodes.width is not None:
        assignments.append((nodes.width.node, nodes.width.input, values.width))
    if nodes.height is not None:
        assignments.append((nodes.height.node, nodes.height.input, values.height))
    if values.reference_resolution is not None:
        if nodes.reference_resolution is None:
            raise ValueError(
                "workflow has no reference_resolution node mapping but a "
                "reference resolution was supplied"
            )
        assignments.append(
            (
                nodes.reference_resolution.node,
                nodes.reference_resolution.input,
                values.reference_resolution,
            )
        )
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
    if values.reference_images:
        if nodes.reference_images is None or nodes.reference_source is None:
            raise ValueError(
                "workflow needs reference_images and reference_source mappings "
                "when reference images are supplied"
            )
        if len(values.reference_images) > 16:
            raise ValueError("a maximum of 16 reference images is supported")
        target_id = nodes.reference_images.node
        target_node = result.get(target_id)
        if not isinstance(target_node, dict):
            raise ValueError(f"workflow has no node {target_id!r}")
        target_inputs = target_node.get("inputs")
        if not isinstance(target_inputs, dict):
            raise ValueError(f"node {target_id!r} has no 'inputs' object")
        base_input = nodes.reference_images.input
        if not any(key.startswith(f"{base_input}.") for key in target_inputs):
            raise ValueError(
                f"node {target_id!r} has no dynamic reference input {base_input!r}"
            )
        # A workflow may contain inputs from an earlier, longer reference list.
        # Remove all of them before installing the current list.
        for key in list(target_inputs):
            if key.startswith(f"{base_input}."):
                del target_inputs[key]

        source_id = nodes.reference_source.node
        source_template = result.get(source_id)
        if not isinstance(source_template, dict):
            raise ValueError(f"workflow has no node {source_id!r}")
        source_inputs = source_template.get("inputs")
        if not isinstance(source_inputs, dict):
            raise ValueError(f"node {source_id!r} has no 'inputs' object")
        if nodes.reference_source.input not in source_inputs:
            raise ValueError(
                f"node {source_id!r} has no input {nodes.reference_source.input!r}"
            )

        numeric_ids = [int(key) for key in result if key.isdigit()]
        next_id = max(numeric_ids, default=0) + 1
        for index, image in enumerate(values.reference_images, start=1):
            if index == 1:
                current_id = source_id
                current_source = source_template
            else:
                while str(next_id) in result:
                    next_id += 1
                current_id = str(next_id)
                next_id += 1
                current_source = deepcopy(source_template)
                result[current_id] = current_source
            current_inputs = current_source["inputs"]
            current_inputs[nodes.reference_source.input] = image
            target_inputs[f"{base_input}.image_{index}"] = [current_id, 0]
    return result
