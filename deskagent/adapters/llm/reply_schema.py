"""Turns a reply contract into the strict JSON schema both providers accept.

They require every field and refuse limits such as a length or a pattern. Those limits still
hold, because our own contract checks each reply after it arrives.
"""

from collections.abc import Mapping
from typing import Any

from deskagent.contracts import Contract

_KEPT = ("type", "description", "enum")


def strict_schema(shape: type[Contract]) -> dict[str, Any]:
    whole = shape.model_json_schema()
    strict = _strict(whole)
    # The contract's own notes are for us, not for the model.
    strict.pop("description", None)
    if "$defs" in whole:
        strict["$defs"] = {name: _strict(part) for name, part in whole["$defs"].items()}
    return strict


def _strict(node: Mapping[str, Any]) -> dict[str, Any]:
    if "$ref" in node:
        return {"$ref": node["$ref"]}  # nothing may stand beside a reference
    strict = {keyword: node[keyword] for keyword in _KEPT if keyword in node}
    if "const" in node:
        strict["enum"] = [node["const"]]
    if "anyOf" in node:
        strict["anyOf"] = [_strict(option) for option in node["anyOf"]]
    if "items" in node:
        strict["items"] = _strict(node["items"])
    if "properties" in node:
        strict["properties"] = {name: _strict(part) for name, part in node["properties"].items()}
        strict["required"] = list(node["properties"])
        strict["additionalProperties"] = False
    return strict
