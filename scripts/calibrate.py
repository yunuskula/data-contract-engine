"""Check whether named regression tests catch specific incorrect implementations."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A single intentional change per trial. Only isolated temporary copies are edited.
CASES = [
    (
        "ignore-required-fields",
        "compat.py",
        "reader.required - writer.required",
        "writer.required - writer.required",
        "test_semantics.py::test_finite_model_all_pairs",
    ),
    (
        "treat-boolean-as-integer",
        "schema.py",
        "type(value) is not TYPES[node.kind]",
        "not isinstance(value, TYPES[node.kind])",
        "test_regressions.py::test_integer_excludes_boolean_and_preserves_large_values",
    ),
    (
        "drop-defaulted-fields",
        "migration.py",
        'elif "ifMissing" in spec:',
        'elif "ifMissing" in spec and False:',
        "test_publication.py::test_cli_roundtrip_and_empty_stream",
    ),
    (
        "invert-backward-direction",
        "cli.py",
        '("backward", old, new)',
        '("backward", new, old)',
        "test_publication.py::test_backward_and_forward_have_distinct_meanings",
    ),
]


def trial(root, test):
    env = {
        **os.environ,
        "PYTHONPATH": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    # The import path is verified in the same process that runs the test.
    runner = (
        "import pathlib, sys, pytest, contract_engine; "
        "assert pathlib.Path(contract_engine.__file__).resolve().parent.parent == pathlib.Path.cwd(); "
        "sys.exit(pytest.main(['-q', '--tb=no', sys.argv[1]]))"
    )
    res = subprocess.run(
        [sys.executable, "-c", runner, "tests/" + test],
        check=False,
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if res.returncode not in (0, 1):
        raise RuntimeError(res.stdout + res.stderr)
    if res.returncode == 1 and "FAILED tests/" + test not in res.stdout.replace("\\", "/"):
        raise RuntimeError(f"unexpected pytest outcome: {res.stdout}")
    return res.returncode


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    observations = []
    for label, filename, good, bad, test in CASES:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for folder in ("contract_engine", "tests", "examples"):
                shutil.copytree(
                    ROOT / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__")
                )
            file = root / "contract_engine" / filename
            code = file.read_text(encoding="utf-8")
            if code.count(good) != 1:
                raise RuntimeError(f"{label}: mutation site changed")
            baseline = trial(root, test)
            file.write_text(code.replace(good, bad), encoding="utf-8")
            mutated = trial(root, test)
            if (baseline, mutated) != (0, 1):
                raise RuntimeError(f"{label}: expected a passing baseline and a failing mutant")
            observations.append(
                {"control": label, "test": test, "baseline_exit": baseline, "mutant_exit": mutated}
            )
    content = json.dumps(observations, indent=2) + "\n"
    if args.output:
        args.output.write_text(content, encoding="utf-8")
    else:
        print(content, end="")


if __name__ == "__main__":
    main()
