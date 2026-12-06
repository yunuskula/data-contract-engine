"""Constructive language inclusion. A failure carries a complete writer record."""

from dataclasses import dataclass

from .schema import pointer


def example(node):
    if node.kind == "object":
        return {k: example(node.properties[k]) for k in sorted(node.required)}
    if node.kind == "array":
        return []
    if node.kind == "integer":
        if node.low is not None and node.low > 0:
            return node.low
        if node.high is not None and node.high < 0:
            return node.high
        return 0
    if node.kind == "string":
        return node.values[0] if node.values else ""
    return False if node.kind == "boolean" else None


@dataclass(frozen=True)
class Conflict:
    path: str
    rule: str
    witness: object


def compare(writer, reader, path=""):
    if writer.kind != reader.kind:
        return Conflict(path, "type", example(writer))
    if writer.kind == "object":
        for key in sorted(reader.required - writer.required):
            return Conflict(pointer(path, key), "required", example(writer))
        for key, child in writer.properties.items():
            child_path = pointer(path, key)
            if key not in reader.properties:
                error = Conflict(child_path, "additionalProperties", example(child))
            else:
                error = compare(child, reader.properties[key], child_path)
            if error:
                record = example(writer)
                record[key] = error.witness
                return Conflict(error.path, error.rule, record)
    elif writer.kind == "array":
        error = compare(writer.items, reader.items, pointer(path, 0))
        if error:
            return Conflict(error.path, error.rule, [error.witness])
    elif writer.kind == "integer":
        if reader.low is not None and (writer.low is None or writer.low < reader.low):
            value = reader.low - 1
            return Conflict(
                path, "minimum", min(value, writer.high) if writer.high is not None else value
            )
        if reader.high is not None and (writer.high is None or writer.high > reader.high):
            value = reader.high + 1
            return Conflict(
                path, "maximum", max(value, writer.low) if writer.low is not None else value
            )
    elif writer.kind == "string" and reader.values is not None:
        if writer.values is None:
            # One more candidate than the size of a finite reader vocabulary.
            choices = (str(i) for i in range(len(reader.values) + 1))
        else:
            choices = writer.values
        accepted = set(reader.values)
        for value in choices:
            if value not in accepted:
                return Conflict(path, "enum", value)
    return None
