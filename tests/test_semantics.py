"""Independent membership oracle and constructive inclusion properties."""

import itertools

from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator as Reference

from contract_engine.compat import compare
from contract_engine.schema import compile_schema, violation


def obj(fields, required=()):
    return {
        "type": "object",
        "properties": fields,
        "required": list(required),
        "additionalProperties": False,
    }


def arr(child):
    return {"type": "array", "items": child}


@st.composite
def integer(draw):
    low, high = sorted(draw(st.tuples(st.integers(-20, 20), st.integers(-20, 20))))
    result = {"type": "integer"}
    if draw(st.booleans()):
        result["minimum"] = low
    if draw(st.booleans()):
        result["maximum"] = high
    return result


leaves = st.one_of(
    integer(),
    st.sampled_from([{"type": t} for t in ("string", "boolean", "null")]),
    st.lists(st.sampled_from(["", "0", "x", "y"]), unique=True, min_size=1).map(
        lambda choices: {"type": "string", "enum": choices}
    ),
)


@st.composite
def record_schema(draw, child):
    fields = draw(st.dictionaries(st.sampled_from(["x", "~y/z", ""]), child, max_size=2))
    required = [k for k in fields if draw(st.booleans())]
    return obj(fields, required)


schemas = st.recursive(
    leaves, lambda child: st.one_of(child.map(arr), record_schema(child)), max_leaves=10
)


def members(schema):
    kind = schema["type"]
    if kind == "object":
        return st.fixed_dictionaries(
            {k: members(v) for k, v in schema["properties"].items() if k in schema["required"]},
            optional={
                k: members(v)
                for k, v in schema["properties"].items()
                if k not in schema["required"]
            },
        )
    if kind == "array":
        return st.lists(members(schema["items"]), max_size=3)
    if kind == "integer":
        return st.integers(schema.get("minimum"), schema.get("maximum"))
    if kind == "string":
        return st.sampled_from(schema["enum"]) if "enum" in schema else st.text(max_size=8)
    return st.booleans() if kind == "boolean" else st.none()


@settings(max_examples=350, deadline=None)
@given(schemas, schemas, st.data())
def test_inclusion_and_counterexample_against_reference(writer, reader, data):
    source, target = compile_schema(writer), compile_schema(reader)
    a, b = Reference(writer), Reference(reader)
    value = data.draw(members(writer))
    assert a.is_valid(value) and violation(source, value) is None
    assert (violation(target, value) is None) == b.is_valid(value)
    assert compare(source, source) is None
    failure = compare(source, target)
    if failure:
        assert a.is_valid(failure.witness)
        assert not b.is_valid(failure.witness)
    else:
        assert b.is_valid(value)


@settings(max_examples=150, deadline=None)
@given(schemas, st.booleans(), st.data())
def test_compatible_extensions_keep_nested_records(child, required, data):
    before = obj({"a": arr(child)}, ["a"] if required else [])
    after = obj({"a": arr(child), "extension": child})
    assert compare(compile_schema(before), compile_schema(after)) is None
    record = data.draw(members(before))
    assert Reference(after).is_valid(record)


def test_finite_model_all_pairs():
    # Complete finite languages: enumerate the entire union before comparing
    # pairs. This also catches an implementation that always returns compatible.
    domains = [
        ({"type": "integer", "minimum": lo, "maximum": hi}, list(range(lo, hi + 1)))
        for lo in range(-1, 2)
        for hi in range(lo, 2)
    ] + [({"type": "string", "enum": list(s)}, list(s)) for s in ("a", "b", "ab")]
    schemas = [obj({})]
    records = [{}]
    for key, (domain, values) in itertools.product(("a", "b"), domains):
        schemas.extend([obj({key: domain}), obj({key: domain}, [key])])
        records.extend({key: v} for v in values)
    for left, right in itertools.product(domains[::3], repeat=2):
        schemas.append(obj({"a": left[0], "b": right[0]}, ["a"]))
        records.extend({"a": a, "b": b} for a, b in itertools.product(left[1], right[1]))
    compiled = [compile_schema(s) for s in schemas]
    refs = [Reference(s) for s in schemas]
    sets = [{i for i, record in enumerate(records) if ref.is_valid(record)} for ref in refs]
    for i, j in itertools.product(range(len(schemas)), repeat=2):
        failure = compare(compiled[i], compiled[j])
        assert (failure is None) == (sets[i] <= sets[j]), (schemas[i], schemas[j])
        if failure:
            assert refs[i].is_valid(failure.witness) and not refs[j].is_valid(failure.witness)
