"""Run from a locked dev environment: lint, semantic tests and installed CLI demo."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    run(sys.executable, "-m", "ruff", "check", ".")
    run(sys.executable, "-m", "ruff", "format", "--check", ".")
    run(sys.executable, "-m", "pytest", "-q")
    cli = str(
        Path(sys.executable).parent
        / ("contract-engine.exe" if os.name == "nt" else "contract-engine")
    )
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "out.jsonl"
        run(
            cli,
            "migrate",
            "examples/v1.json",
            "examples/v2.json",
            "examples/projection.json",
            "examples/input.jsonl",
            str(output),
        )
        expected = (ROOT / "examples/expected.jsonl").read_bytes().replace(b"\r\n", b"\n")
        if output.read_bytes() != expected:
            raise SystemExit("installed CLI output differs from golden fixture")


if __name__ == "__main__":
    main()
