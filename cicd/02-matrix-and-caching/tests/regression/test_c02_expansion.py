"""Regression tests for the matrix-and-caching lesson: the expanded matrix and each job's cache key, as golden files.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
ROOT = LESSON.parents[1]
WF = cicdkit.load_workflow(LESSON / "workflows" / "test-matrix.yml")
JOB = WF["jobs"]["test"]
mx = cicdkit.load_module(LESSON / "scripts" / "matrix_expand.py")

# What runner.os and runner.arch are on each runner label used here.
RUNNERS = {"ubuntu-24.04": ("Linux", "X64"), "ubuntu-24.04-arm": ("Linux", "ARM64"), "macos-15": ("macOS", "ARM64")}


def cache_key(template: str, matrix: dict) -> str:
    os_name, arch = RUNNERS[matrix["os"]]
    values = {"runner.os": os_name, "runner.arch": arch, "matrix.go": matrix["go"],
              "hashFiles('apps/orders/go/go.sum')": "<sha256 of go.sum>"}
    return re.sub(r"\$\{\{\s*(.+?)\s*\}\}", lambda m: values[m.group(1)], template)


def test_expanded_matrix():
    cache = next(s for s in JOB["steps"] if s.get("uses", "").startswith("actions/cache@"))
    jobs = [{"name": mx.job_name(JOB["name"], c), "matrix": c, "cache_key": cache_key(cache["with"]["key"], c)}
            for c in mx.expand(JOB["strategy"]["matrix"])]
    golden(__file__, "expanded-matrix.json", jobs)


def test_go_sum_hash_is_stable():
    golden(__file__, "go-sum-hash.json", {"hashFiles('apps/orders/go/go.sum')": mx.hash_files([ROOT / "apps/orders/go/go.sum"])})
