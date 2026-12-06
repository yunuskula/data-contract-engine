"""Benchmark the installed migration in a fresh worker per sample."""

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


def line(value):
    return (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode()


def dataset(path, size):
    """Independent workload specification. Never imports the engine."""
    expected = hashlib.sha256()
    with path.open("wb") as out:
        for i in range(size):
            phase = "qr"[i % 2]
            row = {"sequence": i, "phase": phase}
            if i % 3:
                row["zone"] = "east" if i % 5 else "west"
            out.write(line(row))
            expected.update(
                line(
                    {
                        "id": i,
                        "region": row.get("zone", "unknown"),
                        "state": "ready" if i % 2 else "queued",
                        "version": 2,
                    }
                )
            )
    return expected.hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sample(input_path, out, count, expected):
    cmd = [
        sys.executable,
        "-m",
        "contract_engine.cli",
        "migrate",
        str(EX / "v1.json"),
        str(EX / "v2.json"),
        str(EX / "projection.json"),
        str(input_path),
        str(out),
    ]
    peak = 0
    start = time.perf_counter_ns()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        proc = psutil.Process(child.pid)
        while child.poll() is None:
            try:
                # Windows venvs may start a small redirector above CPython.
                for member in [proc, *proc.children(recursive=True)]:
                    try:
                        peak = max(peak, member.memory_info().rss)
                    except psutil.NoSuchProcess:
                        continue
            except psutil.NoSuchProcess:
                break
            time.sleep(0.02)
        stdout, stderr = child.communicate()
        if child.returncode:
            raise RuntimeError(stderr.decode())
    elapsed = time.perf_counter_ns() - start
    actual = digest(out)
    if json.loads(stdout)["rows"] != count or actual != expected:
        raise RuntimeError("migration differs from independent workload reference")
    return {
        "elapsed_ns": elapsed,
        "sampled_peak_rss_bytes": peak,
        "output_sha256": actual,
        "output_bytes": out.stat().st_size,
        "rows": count,
    }


def summary(report):
    largest = max(report["workloads"], key=lambda w: w["rows"])
    rows, samples = largest["rows"], largest["samples"]
    rate = rows * 1e9 / statistics.median(s["elapsed_ns"] for s in samples)
    peak = max(s["sampled_peak_rss_bytes"] for s in samples) / 2**20
    return (
        f"On the {rows:,}-row workload, {len(samples)} fresh processes achieved a median "
        f"of **{rate:,.0f} rows/s**. The largest sampled worker RSS was **{peak:.1f} MiB**."
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sizes", type=int, nargs="+", default=[100_000, 1_000_000])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if min(*args.sizes, args.repeats) < 1:
        p.error("sizes and repeats must be positive")
    report = {
        "started_utc": datetime.now(UTC).isoformat(),
        "os": platform.system(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
        "physical_memory_bytes": psutil.virtual_memory().total,
        "host_cpu_percent_before": psutil.cpu_percent(interval=0.25),
        "workloads": [],
    }
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "input"
        for rows in args.sizes:
            expected = dataset(path, rows)
            workload = {
                "rows": rows,
                "input_bytes": path.stat().st_size,
                "input_sha256": digest(path),
                "reference_sha256": expected,
                "samples": [],
            }
            for trial in range(args.repeats):
                out = Path(temp) / "out"
                out.unlink(missing_ok=True)
                record = sample(path, out, rows, expected)
                workload["samples"].append({"trial": trial + 1, **record})
            report["workloads"].append(workload)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(summary(report))


if __name__ == "__main__":
    main()
