# Data Contract Engine

Data Contract Engine checks whether every record a writer can produce is accepted by a reader. It returns a complete JSON counterexample when inclusion fails. For an intentional breaking change, it checks a projection against the destination schema, then migrates JSON Lines through an atomic file replacement.

[Compatibility](#compatibility-as-set-inclusion) · [Projection and publication](#projection-and-publication) · [Verification](#verification) · [Measurements](#numbers)

## Compatibility as set inclusion

Let $L(S)$ denote the values accepted by schema $S$ in the supported integer JSON profile. The writer determines what can appear on the wire. The reader determines what must be accepted.

| Mode | Required inclusion |
|---|---|
| Backward | $L(\mathrm{old}) \subseteq L(\mathrm{new})$ |
| Forward | $L(\mathrm{new}) \subseteq L(\mathrm{old})$ |
| Full | Both inclusions, each with its own verdict |

Making a required field optional can preserve backward compatibility and break forward compatibility. Adding even an optional field to a closed object can break forward compatibility because the old reader rejects that field if it appears. [Inclusion rules](docs/architecture.md#a-constructive-inclusion-check)

### Constructive counterexamples

The checker compares schemas recursively. An object comparison first examines reader-required names, then checks every field the writer can emit. For an incompatible child, the algorithm builds an enclosing writer record and supplies the other required fields. An incompatible array item becomes a singleton array. Scalar failures choose an admissible value outside the reader's bound or enum. For an unrestricted writer string and a finite reader enum with $k$ entries, at least one of $k+1$ distinct decimal strings is missing from that enum. [Implementation](contract_engine/compat.py) · [Why the rules are exact](docs/architecture.md#a-constructive-inclusion-check)

The bundled contract change adds a reader requirement for `/id`. The witness `{"phase":"q","sequence":0}` is valid under the old writer and rejected by the new reader. The path points to the reader's failing rule and the witness is usable as a complete record. [Old schema](examples/v1.json) · [New schema](examples/v2.json)

The comparison walks corresponding schema structures. Its work depends on visited fields, required sets and compared enum entries. It uses hash-table membership during enum inclusion. Sorting missing names, building JSON Pointer paths and constructing a failure witness add work. Building that witness can revisit ancestor subtrees, so a failed comparison is not bounded by a single traversal. No record language is enumerated by the runtime. [Comparison code](contract_engine/compat.py)

## Projection and publication

~~~mermaid
flowchart TD
    plan["Source schema and field mapping"] --> image["Infer output domains and required fields"]
    target["Target schema"] --> proof["Check inferred output against target"]
    image --> proof
    proof -->|"Safe plan"| validate["Decode and validate one source row"]
    input["JSON Lines input"] --> validate
    validate --> transform["Evaluate mapping on original row"]
    transform --> output["Validate target row and write staged output"]
    output -->|"All rows succeed"| commit["Flush, fsync and replace destination"]
~~~

A projection can copy or rename a top-level field, translate a complete string enum, default an absent field or emit a scalar literal. Expressions read the original row, so swaps and fan-out are order-independent. An explicit null remains a value. A fallback applies only to absence. The compiler checks total enum-map coverage and infers the output domain and requiredness before opening data files. Inclusion of that inferred schema in the target establishes safety for this grammar. The runtime still validates both sides of each transformation. [Projection compiler](contract_engine/migration.py) · [Example mapping](examples/projection.json)

With $F$ target expressions, applying the compiled mapping takes $O(F)$ expected dictionary work per row. Total migration also pays for parsing, walking input and output values, checking required fields, enum membership and serialization. Validation currently scans the enum tuple for a membership check. Work accumulates over the stream, while application memory depends on the compiled structures and largest in-flight input and output rows. The staged file grows with output size. [Validation](contract_engine/schema.py) · [Streaming executor](contract_engine/stream.py)

The destination changes at `os.replace` after the staged file is flushed and fsynced. An invalid tail or a flush error leaves the preceding destination intact. On a filesystem with atomic replacement, a reader sees either the old file or a complete replacement. Concurrent successful writers are last-replacement-wins. Process termination may leave a staging file. Directory durability under power loss, network filesystems and multi-file transactions are outside the tested behavior. [Publication tests](tests/test_publication.py) · [Publication contract](docs/architecture.md#file-publication-is-the-commit-point)

## Verification

| Claim | Independent check |
|---|---|
| Inclusion accepts the right pairs within a bounded model | A finite oracle enumerates complete bounded languages and compares inclusion by set containment. [Finite-model test](tests/test_semantics.py#L105) |
| Reported witnesses are valid for the writer and invalid for the reader | Hypothesis generates recursive schemas and writer records. Separately maintained python-jsonschema validates both sides of every reported witness. [Generated tests](tests/test_semantics.py#L80) |
| Transformations preserve the specified mapping | Generated mappings are compared with a separate record expression. Regressions cover swaps, absence versus null, nested values and escaping. [Mapping tests](tests/test_regressions.py) |
| Readers see complete files across the publication boundary | Child-process kills on both sides of replacement, injected flush failure and a malformed tail exercise recovery. [Publication tests](tests/test_publication.py) |
| The suite detects specific incorrect implementations | Four named controls pass on the baseline and fail after isolated mutations to requiredness, numeric type, fallback or direction. [Calibration records](results/calibration.json) |

## Numbers

On the 1,000,000-row workload, 3 fresh processes achieved a median of **27,510 rows/s**. The largest sampled worker RSS was **22.6 MiB**.

| Input rows | Fresh trials | Median elapsed time | Median throughput | Largest sampled worker RSS |
|---:|---:|---:|---:|---:|
| 100,000 | 3 | 3.95 s | 25,332 rows/s | 15.9 MiB |
| 1,000,000 | 3 | 36.35 s | 27,510 rows/s | 22.6 MiB |

Both workloads ran on the same Windows host. Every trial matched the row count and SHA-256 of a separately generated output stream. Timed work includes interpreter startup, JSON I/O, validation, mapping and publication. RSS is the largest sampled value of an individual member of the worker process tree. Sampling can miss brief peaks. The larger run used more sampled memory, and these two short-record workloads do not establish a worst-case bound or a sustained rate for wider records. [Raw trials, input sizes and digests](results/benchmark.json) · [Benchmark implementation](benchmarks/run.py)

The retained report lists the environment and data digests and was introduced with the implementation commit `5ee947e`. It does not embed a source revision. [Evidence commit](https://github.com/yunuskula/data-contract-engine/commit/5ee947e17f249d43f4c286e50b08b4b26ba73a17)

## Reproduce

Use Python 3.11+ and [uv](https://docs.astral.sh/uv/) from the checkout root. The first command deliberately returns `1` with the incompatibility witness.

~~~sh
uv run --locked contract-engine diff examples/v1.json examples/v2.json --mode backward
uv run --locked contract-engine plan examples/v1.json examples/v2.json examples/projection.json
uv run --locked contract-engine migrate examples/v1.json examples/v2.json examples/projection.json examples/input.jsonl migrated.jsonl
uv run --locked contract-engine validate examples/v2.json migrated.jsonl
~~~

Compare the migrated output with the [golden file](examples/expected.jsonl). CLI status `0` means success. Status `1` is an incompatible diff, and status `2` denotes invalid schema or projection, a rejected row or an I/O error. Row failures report the row number and, for schema violations, a JSON Pointer.

~~~sh
uv run --locked python scripts/verify.py
uv run --locked python -m pytest -q tests/test_evidence.py
~~~

The second command checks the retained evidence and README without running the benchmark. To collect a new sample use `uv run --locked python benchmarks/run.py --output repeat.json`. CI verifies Linux and Windows, replays the negative controls on Linux and tests the built wheel outside the checkout. Version tags can publish artifacts after verification. [Workflow](.github/workflows/verify.yml)

## Supported profile and limits

The engine supports closed objects, homogeneous arrays, integers with optional inclusive bounds, strings with optional finite enums, booleans and null. Unknown keywords are rejected. References, unions, open objects, regexes, decimal tokens, cross-field predicates and array cardinality are outside the grammar. Projections address top-level fields, although copied values may be nested. Inputs are UTF-8 and duplicate keys and blank lines are rejected. Documents and rows are capped at 8 MiB, with output length checked after serialization. Python recursion and integer-conversion limits also apply. [Schema compiler](contract_engine/schema.py) · [Input and output handling](contract_engine/stream.py)

## How it was built

OpenAI Codex authored the implementation, tests, workflows, examples and documentation from the requested engineering specification and ran the verification and measurements. All published example data is synthetic. The independent validator is a test dependency. The runtime uses the Python standard library.

[Architecture and invariants](docs/architecture.md) · [MIT license](LICENSE)
