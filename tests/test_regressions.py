import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from jsonschema import Draft202012Validator as Reference
from test_semantics import arr, obj

from contract_engine.compat import compare
from contract_engine.migration import checked_projection
from contract_engine.schema import ContractError, compile_schema, violation
from contract_engine.stream import decode

INT = {"type": "integer"}
TEXT = {"type": "string"}


@pytest.mark.parametrize(
    "writer,reader,path,rule",
    [
        (obj({"a/b~c": arr(INT)}), obj({"a/b~c": arr(TEXT)}), "/a~1b~0c/0", "type"),
        (obj({"x": INT}), obj({"x": INT}, ["x"]), "/x", "required"),
        (obj({"x": INT}), obj({}), "/x", "additionalProperties"),
        ({"type": "integer", "maximum": -9}, {"type": "integer", "minimum": 1}, "", "minimum"),
        ({"type": "integer", "minimum": 20}, {"type": "integer", "maximum": -1}, "", "maximum"),
        (TEXT, {"type": "string", "enum": ["", "0", "1"]}, "", "enum"),
        (arr({"type": "null"}), arr({"type": "boolean"}), "/0", "type"),
    ],
)
def test_breaking_cases(writer, reader, path, rule):
    failure = compare(compile_schema(writer), compile_schema(reader))
    assert (failure.path, failure.rule) == (path, rule)
    assert Reference(writer).is_valid(failure.witness)
    assert not Reference(reader).is_valid(failure.witness)


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object"},
        {"type": "integer", "minimum": True},
        {"type": "integer", "minimum": 5, "maximum": 4},
        {"type": "string", "enum": []},
        {"type": "string", "enum": ["x", "x"]},
        {"type": "array"},
        {"type": "boolean", "default": True},
        {"$ref": "#"},
        obj({}, ["absent"]),
        obj({"x": TEXT}, ["x", "x"]),
        {"type": ["string", "null"]},
    ],
)
def test_rejects_unsupported_or_empty_schemas(schema):
    with pytest.raises(ContractError):
        compile_schema(schema)


@pytest.mark.parametrize(
    "data", [b'{"x":1,"x":2}', b"1e0", b"1.0", b"NaN", b"Infinity", b"\xff", b" ", b'{"x": 01}']
)
def test_wire_rejections(data):
    with pytest.raises(ValueError):
        decode(data)


def test_integer_excludes_boolean_and_preserves_large_values():
    integer = compile_schema(INT)
    assert violation(integer, True) == ("", "type")
    assert decode(b"9007199254740993") == 9007199254740993


@given(
    st.dictionaries(st.sampled_from(["r", "q", "w"]), st.text(max_size=8), min_size=1),
    st.booleans(),
    st.data(),
)
def test_project_against_independent_record_expression(mapping, required, data):
    schema = obj(
        {"code": {"type": "string", "enum": list(mapping)}, "discard": TEXT},
        ["code"] if required else [],
    )
    target = obj(
        {"name": {"type": "string", "enum": sorted(set(mapping.values()))}, "tag": INT},
        ["name", "tag"],
    )
    fallback = next(iter(mapping.values()))
    plan = {
        "fields": {
            "name": {"from": "code", "map": mapping, "ifMissing": fallback},
            "tag": {"literal": 9},
        }
    }
    proj = checked_projection(compile_schema(schema), compile_schema(target), plan)
    record = {"discard": "unused"}
    if required or data.draw(st.booleans()):
        record["code"] = data.draw(st.sampled_from(list(mapping)))
    result = proj.apply(record)
    assert result == {"tag": 9, "name": mapping[record["code"]] if "code" in record else fallback}
    assert Reference(target).is_valid(result)


def test_simultaneous_swap_and_absent_null():
    source = compile_schema(obj({"a": INT, "b": TEXT, "c": {"type": "null"}}, ["a", "b"]))
    target = compile_schema(obj({"a": TEXT, "b": INT, "maybe": {"type": "null"}}, ["a", "b"]))
    plan = {"fields": {"a": {"from": "b"}, "b": {"from": "a"}, "maybe": {"from": "c"}}}
    proj = checked_projection(source, target, plan)
    assert proj.apply({"a": 2, "b": "x"}) == {"a": "x", "b": 2}
    assert proj.apply({"a": 2, "b": "x", "c": None})["maybe"] is None


@pytest.mark.parametrize(
    "spec",
    [
        {"from": "state", "map": {"a": "A"}},
        {"from": "state", "map": {"a": "A", "b": 3}},
        {"from": "missing"},
        {"from": "state", "ifMissing": None},
        {"literal": []},
        {"from": "state", "typo": 1},
        {"from": "state", "literal": 1},
    ],
)
def test_invalid_expressions(spec):
    source = compile_schema(obj({"state": {"type": "string", "enum": ["a", "b"]}}))
    with pytest.raises(ContractError):
        checked_projection(source, source, {"fields": {"state": spec}})


def test_optional_source_cannot_fill_required_target_without_fallback():
    with pytest.raises(ContractError, match="required"):
        checked_projection(
            compile_schema(obj({"x": INT})),
            compile_schema(obj({"y": INT}, ["y"])),
            {"fields": {"y": {"from": "x"}}},
        )


def test_examples_are_distinct_contracts():
    from pathlib import Path

    ex = Path(__file__).resolve().parents[1] / "examples"
    nodes = [
        compile_schema(json.loads((ex / name).read_bytes())) for name in ("v1.json", "v2.json")
    ]
    assert compare(*nodes) and compare(*reversed(nodes))
