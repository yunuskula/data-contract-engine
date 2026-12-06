"""Compile explicit record projections and prove the target accepts their output."""

from dataclasses import dataclass

from .compat import compare
from .schema import ContractError, Node, violation


@dataclass(frozen=True)
class Field:
    target: str
    spec: dict


@dataclass(frozen=True)
class Projection:
    fields: tuple[Field, ...]
    image: Node

    def apply(self, record):
        result = {}
        for field in self.fields:
            spec = field.spec
            if "literal" in spec:
                value = spec["literal"]
            elif spec["from"] in record:
                value = record[spec["from"]]
                if "map" in spec:
                    value = spec["map"][value]
            elif "ifMissing" in spec:
                value = spec["ifMissing"]
            else:
                continue
            result[field.target] = value
        return result


def literal_type(value):
    if value is None:
        return Node("null")
    if type(value) is bool:
        return Node("boolean")
    if type(value) is int:
        return Node("integer", low=value, high=value)
    if type(value) is str:
        return Node("string", values=(value,))
    raise ContractError("literal must be a scalar in the integer JSON profile")


def compile_projection(source, plan):
    if source.kind != "object":
        raise ContractError("migration source must be a closed object")
    if (
        not isinstance(plan, dict)
        or set(plan) != {"fields"}
        or not isinstance(plan["fields"], dict)
    ):
        raise ContractError("plan requires exactly one fields object")
    properties = {}
    required = set()
    fields = []
    for name, spec in sorted(plan["fields"].items()):
        if not isinstance(spec, dict):
            raise ContractError(f"{name!r}: expected a field expression")
        if set(spec) == {"literal"}:
            node = literal_type(spec["literal"])
            required.add(name)
        else:
            src = spec.get("from")
            if (
                set(spec) - {"from", "map", "ifMissing"}
                or not isinstance(src, str)
                or src not in source.properties
            ):
                raise ContractError(f"{name!r}: invalid source field or expression")
            node = source.properties[src]
            if "map" in spec:
                mapping = spec["map"]
                if (
                    node.values is None
                    or not isinstance(mapping, dict)
                    or set(mapping) != set(node.values)
                    or any(type(v) is not str for v in mapping.values())
                ):
                    raise ContractError(f"{name!r}: map must cover the source string enum exactly")
                node = Node("string", values=tuple(sorted(set(mapping.values()))))
            if "ifMissing" in spec and violation(node, spec["ifMissing"]):
                raise ContractError(f"{name!r}: ifMissing is outside the output field domain")
            if src in source.required or "ifMissing" in spec:
                required.add(name)
        properties[name] = node
        fields.append(Field(name, spec))
    return Projection(tuple(fields), Node("object", properties, frozenset(required)))


def checked_projection(source, target, plan):
    projection = compile_projection(source, plan)
    error = compare(projection.image, target)
    if error:
        raise ContractError(f"unsafe projection at {error.path!r}: {error.rule}")
    return projection
