"""Compile the supported closed, inhabited subset of JSON Schema."""

from __future__ import annotations

from dataclasses import dataclass, field


class ContractError(ValueError):
    """A contract, plan or record is outside the supported profile."""


def pointer(parent, key):
    return parent + "/" + str(key).replace("~", "~0").replace("/", "~1")


@dataclass(frozen=True)
class Node:
    kind: str
    properties: dict[str, Node] = field(default_factory=dict)
    required: frozenset[str] = frozenset()
    items: Node | None = None
    values: tuple[str, ...] | None = None
    low: int | None = None
    high: int | None = None


KEYWORDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items"},
    "integer": {"minimum", "maximum"},
    "string": {"enum"},
    "boolean": set(),
    "null": set(),
}


def compile_schema(raw, path=""):
    def fail(message):
        raise ContractError(f"schema at {path!r}: {message}")

    if not isinstance(raw, dict):
        fail("expected a schema object")
    kind = raw.get("type")
    if not isinstance(kind, str) or kind not in KEYWORDS:
        fail("unsupported or missing type")
    unknown = raw.keys() - KEYWORDS[kind] - {"type"}
    if unknown:
        fail(f"unsupported keywords: {sorted(unknown)}")
    if kind == "object":
        fields = raw.get("properties")
        required = raw.get("required", [])
        if raw.get("additionalProperties") is not False or not isinstance(fields, dict):
            fail("objects require properties and additionalProperties=false")
        if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
            fail("required must be a list of field names")
        if len(set(required)) != len(required) or set(required) - fields.keys():
            fail("duplicate or undeclared required field")
        return Node(
            kind,
            {
                k: compile_schema(v, pointer(pointer(path, "properties"), k))
                for k, v in sorted(fields.items())
            },
            frozenset(required),
        )
    if kind == "array":
        return Node(kind, items=compile_schema(raw.get("items"), pointer(path, "items")))
    if kind == "string" and "enum" in raw:
        values = raw["enum"]
        if (
            not isinstance(values, list)
            or not values
            or any(type(v) is not str for v in values)
            or len(set(values)) != len(values)
        ):
            fail("enum requires distinct strings and at least one member")
        return Node(kind, values=tuple(sorted(values)))
    if kind == "integer":
        for key in ("minimum", "maximum"):
            if key in raw and type(raw[key]) is not int:
                fail(f"{key} must be an integer")
        low, high = raw.get("minimum"), raw.get("maximum")
        if low is not None and high is not None and low > high:
            fail("empty integer interval")
        return Node(kind, low=low, high=high)
    return Node(kind)


TYPES = {
    "object": dict,
    "array": list,
    "integer": int,
    "boolean": bool,
    "null": type(None),
    "string": str,
}


def violation(node, value, path=""):
    """Return the first failing JSON Pointer and rule, or None on success."""
    if type(value) is not TYPES[node.kind]:
        return path, "type"
    if node.kind == "object":
        missing = node.required.difference(value)
        if missing:
            return pointer(path, min(missing)), "required"
        for key, item in value.items():
            if key not in node.properties:
                return pointer(path, key), "additionalProperties"
            error = violation(node.properties[key], item, pointer(path, key))
            if error:
                return error
    elif node.kind == "array":
        for i, item in enumerate(value):
            error = violation(node.items, item, pointer(path, i))
            if error:
                return error
    elif node.kind == "integer":
        if node.low is not None and value < node.low:
            return path, "minimum"
        if node.high is not None and value > node.high:
            return path, "maximum"
    elif node.values is not None and value not in node.values:
        return path, "enum"
    return None
