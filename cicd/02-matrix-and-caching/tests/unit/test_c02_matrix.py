"""Unit tests for the matrix-and-caching lesson: the workflow's rules, GitHub's matrix semantics, and the cache key.

Author: Animesh Kumar Dubey
"""

import hashlib
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
ROOT = LESSON.parents[1]
WF = cicdkit.load_workflow(LESSON / "workflows" / "test-matrix.yml")
JOB = WF["jobs"]["test"]
mx = cicdkit.load_module(LESSON / "scripts" / "matrix_expand.py")
plan = cicdkit.load_module(LESSON.parent / "01-actions-anatomy" / "scripts" / "plan.py")

# The example from GitHub's documentation for include ("Expanding or adding matrix configurations").
DOCS_MATRIX = {
    "fruit": ["apple", "pear"], "animal": ["cat", "dog"],
    "include": [{"color": "green"}, {"color": "pink", "animal": "cat"}, {"fruit": "apple", "shape": "circle"},
                {"fruit": "banana"}, {"fruit": "banana", "animal": "cat"}],
}
DOCS_RESULT = [
    {"fruit": "apple", "animal": "cat", "color": "pink", "shape": "circle"},
    {"fruit": "apple", "animal": "dog", "color": "green", "shape": "circle"},
    {"fruit": "pear", "animal": "cat", "color": "pink"},
    {"fruit": "pear", "animal": "dog", "color": "green"},
    {"fruit": "banana"},
    {"fruit": "banana", "animal": "cat"},
]


def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repository_rules():
    assert cicdkit.rule_problems(WF) == []


def test_strategy_settings():
    strategy = JOB["strategy"]
    assert strategy["fail-fast"] is False
    assert strategy["max-parallel"] == 4
    assert JOB["continue-on-error"] == "${{ matrix.experimental == true }}"


def test_documented_include_example():
    assert mx.expand(DOCS_MATRIX) == DOCS_RESULT


def test_exclude_matches_on_the_keys_it_names():
    jobs = mx.expand({"os": ["a", "b"], "go": [1, 2], "exclude": [{"os": "a"}, {"os": "b", "go": 2}]})
    assert jobs == [{"os": "b", "go": 1}]


def test_include_never_changes_an_original_value():
    jobs = mx.expand({"os": ["linux"], "go": [1], "include": [{"go": 2, "experimental": True}]})
    assert jobs == [{"os": "linux", "go": 1}, {"go": 2, "experimental": True}]


def test_include_can_add_back_an_excluded_combination():
    jobs = mx.expand({"os": ["a", "b"], "exclude": [{"os": "b"}], "include": [{"os": "b"}]})
    assert jobs == [{"os": "a"}, {"os": "b"}]


@pytest.mark.parametrize("matrix,message", [
    ({"os": []}, "non-empty list"),
    ({"os": ["a"], "exclude": [{"arch": "arm"}]}, "not in the matrix"),
    ({"a": list(range(17)), "b": list(range(16))}, "GitHub allows 256"),
    ("${{ fromJSON(needs.plan.outputs.matrix) }}", "is an expression"),
])
def test_invalid_matrices(matrix, message):
    with pytest.raises(ValueError, match=message):
        mx.expand(matrix)


def test_the_workflow_matrix():
    jobs = mx.expand(JOB["strategy"]["matrix"])
    assert len(jobs) == 6
    assert not [j for j in jobs if j["os"] == "macos-15" and j["store"] == "postgres"]
    assert [j for j in jobs if j.get("race")] == [{"os": "ubuntu-24.04", "go": "1.27", "store": "postgres", "race": True}]
    assert [j["go"] for j in jobs if j.get("experimental")] == ["stable"]


def evaluate(expr: str, matrix: dict) -> object:
    inner = expr.strip()[3:-2]
    return plan.Evaluator({"matrix": matrix}).evaluate(inner)


def test_the_database_exists_only_for_postgres_jobs():
    image = JOB["services"]["postgres"]["image"]
    url = JOB["env"]["DATABASE_URL"]
    for job in mx.expand(JOB["strategy"]["matrix"]):
        postgres = job["store"] == "postgres"
        assert evaluate(image, job) == ("postgres:17.12" if postgres else "")
        assert bool(evaluate(url, job)) is postgres
        assert evaluate(JOB["continue-on-error"], job) is bool(job.get("experimental"))


def test_cache_key_parts():
    cache = next(s for s in JOB["steps"] if s.get("uses", "").startswith("actions/cache@"))
    key = cache["with"]["key"]
    for part in ["runner.os", "runner.arch", "matrix.go", "hashFiles('apps/orders/go/go.sum')"]:
        assert part in key
    restore_keys = [k for k in cache["with"]["restore-keys"].splitlines() if k]
    assert restore_keys == [key.split("${{ hashFiles")[0]], "the restore key is the key without the go.sum hash"
    setup_go = next(s for s in JOB["steps"] if s.get("uses", "").startswith("actions/setup-go@"))
    assert setup_go["with"]["cache"] is False, "two caches of the same folders would fight"


def test_hash_files(tmp_path):
    a, b = tmp_path / "a.sum", tmp_path / "b.sum"
    a.write_text("x\n")
    b.write_text("y\n")
    expected = hashlib.sha256(hashlib.sha256(b"x\n").digest() + hashlib.sha256(b"y\n").digest()).hexdigest()
    assert mx.hash_files([b, a]) == expected
    assert mx.hash_files([tmp_path / "missing"]) == ""
    before = mx.hash_files([a])
    a.write_text("x\nz\n")
    assert mx.hash_files([a]) != before


def test_restore_order():
    saved = [("go-Linux-X64-1.27-aaa", 1), ("go-Linux-X64-1.27-bbb", 2), ("go-Linux-ARM64-1.27-ccc", 3)]
    prefix = ["go-Linux-X64-1.27-"]
    assert mx.restore("go-Linux-X64-1.27-aaa", prefix, saved) == ("go-Linux-X64-1.27-aaa", "exact")
    assert mx.restore("go-Linux-X64-1.27-new", prefix, saved) == ("go-Linux-X64-1.27-bbb", "partial")
    assert mx.restore("go-macOS-ARM64-1.27-aaa", ["go-macOS-ARM64-1.27-"], saved) == (None, "miss")


def test_smoke_script_passes_shellcheck():
    out = cicdkit.shellcheck(LESSON / "scripts" / "smoke.sh")
    assert out.returncode == 0, out.stdout
