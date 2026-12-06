"""Strict JSON decoding and failure-atomic JSON Lines publication."""

import json
import os
import tempfile
from pathlib import Path

from .schema import ContractError, violation

MAX_BYTES = 8 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _unsupported_number(token):
    raise ContractError("expected integer JSON number syntax")


def decode(data):
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_float=_unsupported_number,
        parse_constant=_unsupported_number,
    )


def load_document(path):
    with open(path, "rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ContractError("document exceeds byte limit")
    return decode(data)


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode(
        "ascii"
    )


def require_valid(schema, value, label):
    error = violation(schema, value)
    if error:
        path, rule = error
        raise ContractError(f"{label} at {path!r}: {rule}")


def process(source, records, *, projection=None, target=None, sink=None):
    count = 0
    while line := records.readline(MAX_BYTES + 1):
        count += 1
        try:
            if len(line) > MAX_BYTES:
                raise ContractError("row exceeds byte limit")
            value = decode(line)
            require_valid(source, value, "input")
            if projection is not None:
                output = projection.apply(value)
                require_valid(target, output, "output")
                serialized = encode(output)
                if len(serialized) + 1 > MAX_BYTES:
                    raise ContractError("output row exceeds byte limit")
                sink.write(serialized + b"\n")
        except (ValueError, RecursionError) as exc:
            raise ContractError(f"row {count}: {exc}") from exc
    return count


def migrate_file(source, target, projection, records, destination):
    destination = Path(destination)
    if destination.exists() and os.path.samefile(records, destination):
        raise ContractError("input and output must be distinct files")
    temp = None
    try:
        with (
            open(records, "rb") as stream,
            tempfile.NamedTemporaryFile(
                dir=destination.parent, prefix=".contract-", delete=False
            ) as sink,
        ):
            temp = Path(sink.name)
            count = process(source, stream, projection=projection, target=target, sink=sink)
            sink.flush()
            os.fsync(sink.fileno())
        os.replace(temp, destination)
        return count
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
