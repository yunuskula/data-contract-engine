"""Recompute the published claim from individual timed samples."""

import json
import re
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def test_benchmark_observations_and_readme():
    report = json.loads((ROOT / "results/benchmark.json").read_bytes())
    workloads = report["workloads"]
    assert sorted(w["rows"] for w in workloads) == [100_000, 1_000_000]
    for w in workloads:
        assert w["input_bytes"] > w["rows"] and re.fullmatch("[a-f0-9]{64}", w["input_sha256"])
        assert re.fullmatch("[a-f0-9]{64}", w["reference_sha256"])
        assert [s["trial"] for s in w["samples"]] == [1, 2, 3]
        for s in w["samples"]:
            assert s["rows"] == w["rows"]
            assert s["output_sha256"] == w["reference_sha256"]
            assert s["elapsed_ns"] > 0 and s["sampled_peak_rss_bytes"] > 0
            assert s["output_bytes"] > w["rows"]
    largest = max(workloads, key=lambda w: w["rows"])
    n = largest["rows"]
    trials = largest["samples"]
    rate = median(n * 1e9 / s["elapsed_ns"] for s in trials)
    rss = max(s["sampled_peak_rss_bytes"] for s in trials) / 2**20
    claim = (
        f"On the {n:,}-row workload, {len(trials)} fresh processes achieved a median "
        f"of **{rate:,.0f} rows/s**. The largest sampled worker RSS was **{rss:.1f} MiB**."
    )
    assert claim in (ROOT / "README.md").read_text(encoding="utf-8")
