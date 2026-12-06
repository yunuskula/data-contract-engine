import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from contract_engine import stream
from contract_engine.cli import main

EX = Path(__file__).resolve().parents[1] / "examples"
SCHEMAS = [str(EX / "v1.json"), str(EX / "v2.json")]
ARGS = [*SCHEMAS, str(EX / "projection.json")]


@pytest.mark.parametrize(
    "mode,keys",
    [("full", ["backward", "forward"]), ("backward", ["backward"]), ("forward", ["forward"])],
)
def test_directional_cli(mode, keys, capsys):
    assert main(["diff", *SCHEMAS, "--mode", mode]) == 1
    report = json.loads(capsys.readouterr().out)
    assert list(report) == keys
    assert all("witness" in report[k]["conflict"] for k in keys)


def test_backward_and_forward_have_distinct_meanings(tmp_path, capsys):
    old, new = tmp_path / "old", tmp_path / "new"
    old.write_text('{"type":"integer","minimum":0}')
    new.write_text('{"type":"integer","minimum":-1}')
    assert main(["diff", str(old), str(new)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["backward"]["compatible"]
    assert report["forward"]["conflict"]["witness"] == -1


def test_cli_roundtrip_and_empty_stream(tmp_path, capsys):
    dest = tmp_path / "target"
    src = EX / "input.jsonl"
    assert main(["plan", *ARGS]) == 0
    assert main(["migrate", *ARGS, str(src), str(dest)]) == 0
    assert dest.read_bytes() == (EX / "expected.jsonl").read_bytes().replace(b"\r\n", b"\n")
    assert main(["validate", SCHEMAS[1], str(dest)]) == 0
    assert main(["diff", SCHEMAS[0], SCHEMAS[0]]) == 0
    empty = tmp_path / "empty"
    empty.touch()
    assert main(["migrate", *ARGS, str(empty), str(dest)]) == 0
    assert dest.read_bytes() == b""


def test_invalid_tail_preserves_previous_snapshot(tmp_path, capsys):
    src, dest = tmp_path / "rows", tmp_path / "target"
    src.write_bytes(
        (EX / "input.jsonl").read_bytes().rstrip() + b'\n{"sequence":false,"phase":"q"}\n'
    )
    dest.write_bytes(b"previous")
    assert main(["migrate", *ARGS, str(src), str(dest)]) == 2
    assert "row 3" in json.loads(capsys.readouterr().err)["error"]
    assert dest.read_bytes() == b"previous"
    assert not list(tmp_path.glob(".contract-*"))


def test_io_error_preserves_destination(tmp_path, monkeypatch):
    dest = tmp_path / "target"
    dest.write_bytes(b"previous")

    def fail(_):
        raise OSError("fsync failed")

    monkeypatch.setattr(os, "fsync", fail)
    assert main(["migrate", *ARGS, str(EX / "input.jsonl"), str(dest)]) == 2
    assert dest.read_bytes() == b"previous"
    assert not list(tmp_path.glob(".contract-*"))


def test_input_alias_and_output_expansion(tmp_path, monkeypatch, capsys):
    src = tmp_path / "input"
    src.write_bytes(b'{"x":"z"}\n')
    assert main(["migrate", *ARGS, str(src), str(src)]) == 2
    assert src.read_bytes() == b'{"x":"z"}\n'
    # Check expansion at the stream boundary independently of document limits.
    from io import BytesIO

    from test_semantics import obj

    from contract_engine.migration import checked_projection
    from contract_engine.schema import compile_schema

    one = compile_schema(obj({"x": {"type": "string"}}, ["x"]))
    plan = checked_projection(one, one, {"fields": {"x": {"from": "x"}}})
    monkeypatch.setattr(stream, "MAX_BYTES", 16)
    with pytest.raises(ValueError, match="output row"):
        stream.process(
            one, BytesIO('{"x":"éé"}\n'.encode()), projection=plan, target=one, sink=BytesIO()
        )
    with pytest.raises(ValueError, match="row exceeds"):
        stream.process(one, BytesIO(b" " * 17))


# The child parks at the syscall boundary. The parent kills the process;
# ordinary exception unwinding cannot clean up or publish on its behalf.
CRASH_CHILD = """
import os, sys, time
from pathlib import Path
from contract_engine.cli import main
phase, marker, *args = sys.argv[1:]
replace = os.replace
def intercept(src, dst):
    if phase == "after":
        replace(src, dst)
    Path(marker).touch()
    time.sleep(90)
os.replace = intercept
sys.exit(main(args))
"""


@pytest.mark.parametrize("phase", ["before", "after"])
def test_process_death_at_publication_boundary(phase, tmp_path):
    dest, marker = tmp_path / "target", tmp_path / "ready"
    dest.write_bytes(b"previous")
    args = ["migrate", *ARGS, str(EX / "input.jsonl"), str(dest)]
    child = subprocess.Popen([sys.executable, "-c", CRASH_CHILD, phase, str(marker), *args])
    try:
        deadline = time.monotonic() + 20
        while not marker.exists():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        child.kill()
        child.wait(timeout=10)
        expected = (EX / "expected.jsonl").read_bytes().replace(b"\r\n", b"\n")
        assert dest.read_bytes() == (b"previous" if phase == "before" else expected)
        assert main(args) == 0
        assert dest.read_bytes() == expected
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
