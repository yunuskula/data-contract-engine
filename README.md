# Data Contract Engine

Check a proposed schema change before deploying a producer or a consumer. When a change breaks compatibility, the CLI returns a concrete JSON value the writer can emit and the reader rejects. For intentional breaks, it can prove a field mapping safe and apply it to a JSON Lines file with atomic publication.

## Try the example

A queue exports `sequence` and a short `phase` code. Its new consumer expects `id`, a spelled-out `state`, a required region and a schema version. From the checkout, use Python 3.11+ and [uv](https://docs.astral.sh/uv/):

```sh
uv run --locked contract-engine diff examples/v1.json examples/v2.json --mode backward
```

This command intentionally exits with status 1. Its witness, `{"phase":"q","sequence":0}`, is a valid old record missing the new reader's `/id`. To move the data through the approved projection:

```sh
uv run --locked contract-engine plan examples/v1.json examples/v2.json examples/projection.json
uv run --locked contract-engine migrate examples/v1.json examples/v2.json examples/projection.json examples/input.jsonl migrated.jsonl
uv run --locked contract-engine validate examples/v2.json migrated.jsonl
```

The example produces `{"id":7,"region":"unknown","state":"queued","version":2}` for the first input row. Compare the entire output with [the golden file](examples/expected.jsonl).

## Compatibility and exit codes

| Diff mode | Question |
| --- | --- |
| `backward` | Can the new reader consume every record the old writer could produce? |
| `forward` | Can the old reader consume every record the new writer could produce? |
| `full` (default) | Do both directions hold? Each direction has its own verdict. |

For example, making a required field optional passes backward compatibility and can break forward compatibility. In a closed object, adding an optional field can also break forward compatibility: an updated writer may emit it and the old reader rejects unknown fields.

A successful command exits with 0. Incompatible `diff` exits with 1 and writes a machine-readable report to stdout. Invalid contracts, unsafe plans, rejected rows and I/O errors exit with 2 and write a diagnostic to stderr. Record diagnostics carry a one-based row number and a JSON Pointer when a schema rule fails. The empty pointer refers to the root.

## Contract and migration language

Contracts use an explicit subset of JSON Schema Draft 2020-12. Unrecognized keywords stop compilation.

| Type | Supported constraints |
| --- | --- |
| `object` | Named `properties`, optional `required` list and mandatory `additionalProperties: false`. Objects can nest. |
| `array` | A single `items` schema for every element. |
| `integer` | Optional inclusive `minimum` and `maximum`. |
| `string` | Unrestricted text or a nonempty `enum` of distinct strings. |
| `boolean`, `null` | Exact JSON types. |

A migration projects a closed source object into a target object. Names in `fields` are output keys. Expressions can copy or rename a source field, translate an entire string enum, supply a fallback for an absent field, or emit a scalar literal. Unselected fields are dropped. A copied nested value retains its structure. All expressions read the original row, including during swaps. The compiler checks required fields, target domains and completeness of enum maps before opening the data file. The executor validates both input and output records. See the [example projection](examples/projection.json) and [inclusion argument and architecture decisions](docs/architecture.md).

## Verification

From a clean clone, run the locked suite and installed-command demo with:

```sh
uv run --locked python scripts/verify.py
```

| Claim | Evidence |
| --- | --- |
| Reported counterexamples work with an independent validator | Hypothesis generates recursive contracts and writer records. Every reported witness must pass the writer and fail the reader under python-jsonschema. [Properties](tests/test_semantics.py) |
| The checker can recognize compatible pairs as well as breaking pairs | A finite record model enumerates complete bounded languages and compares every schema pair with set inclusion. [Differential oracle](tests/test_semantics.py) |
| Mappings preserve values, requiredness and types | Generated enum mappings are compared with a separate record expression. Regressions cover swaps, missing versus null, disjoint bounds, nested arrays and escaped field names. [Cases](tests/test_regressions.py) |
| A failed migration preserves the preceding file | Tests kill a real child process on both sides of replacement, inject a flush failure, and reject a malformed tail. Retries reproduce the golden bytes. [Publication tests](tests/test_publication.py) |
| Tests detect specific incorrect implementations | Isolated copies omit a requirement, admit booleans as integers, drop a fallback or reverse the backward check. Each named test passes on the baseline and fails on its mutation. [Calibration results](results/calibration.json) · [Replay script](scripts/calibrate.py) |

To replay the negative controls, run `uv run --locked python scripts/calibrate.py`. CI replays calibration on Linux, exercises the CLI on Linux and Windows, builds a wheel and source archive, and installs the wheel in an empty environment. Version tags publish the tested artifacts with SHA-256 checksums to GitHub Releases. [Workflow](.github/workflows/verify.yml)

## Numbers

On the 1,000,000-row workload, 3 fresh processes achieved a median of **27,510 rows/s**. The largest sampled worker RSS was **22.6 MiB**.

The generator produces deterministic synthetic rows with alternating enum codes and a periodically absent region. Each timed worker processes a fresh output file. Every trial must match the row count and SHA-256 digest of a separately generated expected stream. Timing includes interpreter startup and file publication. The sampler polls the CLI process tree and records the largest observed RSS of an individual member, including the interpreter on Windows. Sampling can miss brief peaks. The raw file includes host characteristics, input and output sizes, digests and individual trial timings. These are local measurements on short records. [Raw measurements](results/benchmark.json) · [Benchmark code](benchmarks/run.py)

```sh
uv run --locked python benchmarks/run.py --output repeat.json
```

## Operational limits

- Inputs are UTF-8 JSON documents and JSON Lines with integer number syntax. Duplicate keys, blank lines, decimal and exponential tokens, and nonfinite numbers are rejected. The per-document and per-row byte limit is 8 MiB including a row's line ending. Interpreter recursion and integer conversion limits also apply.
- The schema language excludes references, unions, regexes, open objects, decimals, cross-field predicates and array cardinality. Projection expressions operate on top-level field names. Custom code and network resolution are outside the language.
- Rows are processed one at a time. Peak memory depends on schema size, the largest input row and its expanded projection. The output size check occurs after serialization.
- Publication assumes atomic replacement on the destination filesystem. A killed process can leave an unused sibling temp file. Concurrent successful writers use last-replacement-wins semantics. Power loss, network filesystems and multi-file commits are outside the tested guarantee.

## How it was built

OpenAI Codex authored the implementation, tests, workflows, examples and documentation from the requested engineering specification and ran the verification and measurements. All published example data is synthetic. The independent validator is a test dependency. The runtime uses the Python standard library.

[MIT license](LICENSE)
