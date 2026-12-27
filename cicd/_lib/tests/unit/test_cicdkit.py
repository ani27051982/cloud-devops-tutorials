"""Unit tests for the section's helpers (cicdkit) and lint_lesson.py, with stand-ins for the CLIs they wrap.

Author: Animesh Kumar Dubey

The lessons' tests run cicdkit against the real actionlint, kubeconform and
kustomize in CI; here each of those is a small stand-in on PATH that records its
arguments, so the helpers' own logic (what they pass, what they return) is tested
on any machine.
"""

import runpy
import sys
import time
from pathlib import Path

import pytest

import cicdkit

LIB = Path(__file__).resolve().parents[2]
SECTION = LIB.parent
LINT_LESSON = LIB / "lint_lesson.py"
ANATOMY = SECTION / "01-actions-anatomy"

RECORD = 'printf "%s\\n" "$PWD" "$@" >"$STUB_LOG"; '


@pytest.fixture
def on_path(stub_bin, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", stub_bin.env()["PATH"])
    monkeypatch.setenv("STUB_LOG", str(tmp_path / "stub.log"))
    return stub_bin


def logged(tmp_path) -> list[str]:
    return (tmp_path / "stub.log").read_text().splitlines()


@pytest.mark.parametrize("on,expected", [
    ("push", {"push": None}),
    (["push", "pull_request"], {"push": None, "pull_request": None}),
    ({"workflow_call": {}}, {"workflow_call": {}}),
    (None, {}),
])
def test_triggers_in_every_shape(on, expected):
    wf = {} if on is None else {"on": on}
    assert cicdkit.triggers(wf) == expected


def test_load_workflow_restores_on(tmp_path):
    path = tmp_path / "wf.yml"
    path.write_text("on: [push]\njobs: {}\n")
    assert cicdkit.load_workflow(path) == {"on": ["push"], "jobs": {}}
    path.write_text("name: x\n'on': push\n")
    assert cicdkit.load_workflow(path) == {"name": "x", "on": "push"}


def test_uses_and_run_scripts():
    wf = {"jobs": {"call": {"uses": "org/repo/.github/workflows/ci.yml@v1"},
                   "build": {"steps": [{"uses": "actions/checkout@v4"}, {"run": "make"}, {"name": "empty"}]},
                   "none": {"steps": None}}}
    assert cicdkit.uses_of(wf) == ["org/repo/.github/workflows/ci.yml@v1", "actions/checkout@v4"]
    assert cicdkit.run_scripts(wf) == [("build", "make")]


@pytest.mark.parametrize("ref,ok", [
    ("./.github/actions/setup", True),
    ("actions/checkout@v4", True),
    ("actions/checkout@" + "a" * 40, True),
    ("actions/checkout@main", False),
    ("docker://alpine:3.22", True),
    ("docker://alpine@sha256:" + "0" * 64, True),
    ("docker://alpine", False),
    ("docker://alpine:latest", False),
])
def test_pinned(ref, ok):
    assert cicdkit.pinned(ref) is ok


@pytest.mark.parametrize("image,ok", [
    ("postgres:17.12", True),
    ("postgres", False),
    ("postgres:latest", False),
    ("postgres:latest@sha256:" + "1" * 64, True),
    ("Not An Image", False),
])
def test_image_pinned(image, ok):
    assert cicdkit.image_pinned(image) is ok


def test_job_images():
    job = {"container": "golang:1.27", "services": {"db": {"image": "${{ matrix.db == 'pg' && 'postgres:17.12' || '' }}"},
                                                    "cache": "redis:8.2", "off": {"image": ""}}}
    assert cicdkit.job_images(job) == ["golang:1.27", "postgres:17.12", "redis:8.2"]
    assert cicdkit.job_images({"container": {"image": "node:24"}}) == ["node:24"]


def test_write_permissions():
    assert cicdkit.write_permissions(None) == set() and cicdkit.write_permissions({}) == set()
    assert cicdkit.write_permissions("write-all") == {"*"}
    assert cicdkit.write_permissions("read-all") == set()
    assert cicdkit.write_permissions({"contents": "read", "packages": "write", "id-token": "none"}) == {"packages"}


def test_rule_problems_for_write_all_calls_and_images():
    wf = {"on": {"workflow_call": {}}, "permissions": "write-all", "jobs": {
        "call": {"uses": "org/repo/.github/workflows/x.yml@main", "permissions": {"contents": "write"}},
        "run": {"timeout-minutes": 5, "runs-on": "ubuntu-24.04", "container": "golang"}}}
    assert cicdkit.rule_problems(wf, allowed_writes={"call": {"contents"}}) == [
        "top-level permissions grant write: ['*']",
        "job call calls an unpinned workflow: org/repo/.github/workflows/x.yml@main",
        "job run uses an unpinned container image: golang"]


def test_rule_problems_for_moving_runners_and_actions():
    wf = {"permissions": {"contents": "write"}, "concurrency": "x", "jobs": {"j": {
        "runs-on": "ubuntu-latest", "permissions": {"packages": "write"},
        "steps": [{"uses": "docker://alpine"}, {"run": "echo ${{ github.head_ref }}"}]}}}
    assert cicdkit.rule_problems(wf) == [
        "top-level permissions grant write: ['contents']",
        "job j grants write it does not need: ['packages']",
        "job j has no timeout-minutes (the default is 360)",
        "job j runs on a moving image: ubuntu-latest",
        "job j uses an unpinned action: docker://alpine",
        "job j expands untrusted event text inside run: (use env: instead)"]


def test_levels_and_cycles():
    graph = cicdkit.needs_graph({"jobs": {"a": {}, "b": {"needs": "a"}, "c": {"needs": ["a", "b"]}}})
    assert graph == {"a": [], "b": ["a"], "c": ["a", "b"]}
    assert cicdkit.levels(graph) == [["a"], ["b"], ["c"]]
    with pytest.raises(ValueError, match=r"cycle in needs: \['x', 'y'\]"):
        cicdkit.levels({"x": ["y"], "y": ["x"]})


def test_output_problems_names_each_broken_link(tmp_path):
    lesson = tmp_path / "cicd" / "09-x"
    (lesson / "scripts").mkdir(parents=True)
    (lesson / "scripts" / "v.sh").write_text('echo "other=1" >>"$GITHUB_OUTPUT"\n')
    wf = {"jobs": {
        "meta": {"outputs": {"version": "${{ steps.v.outputs.version }}", "gone": "${{ steps.nope.outputs.x }}",
                             "plain": "fixed"},
                 "steps": [{"id": "v", "run": "bash cicd/09-x/scripts/v.sh"}]},
        "use": {"if": "needs.meta.outputs.missing == 'x'", "steps": []}}}
    assert cicdkit.output_problems(wf, lesson) == [
        "needs.meta.outputs.missing is read but job meta has no output missing",
        "cicd/09-x/scripts/v.sh never writes version= to GITHUB_OUTPUT",
        "job meta output gone reads step nope, which does not exist"]
    assert cicdkit.output_problems(wf)[-1] == "job meta output gone reads step nope, which does not exist"


def test_load_module_names_by_path():
    mod = cicdkit.load_module(SECTION / "01-actions-anatomy" / "scripts" / "summarize.py")
    assert mod.__name__ == "cicd_01_actions_anatomy_scripts_summarize"
    assert sys.modules[mod.__name__] is mod


def test_sandbox_lays_out_a_repository(tmp_path):
    lesson = SECTION / "03-reusable-workflows-and-composite-actions"
    repo = cicdkit.sandbox(lesson, tmp_path / "repo")
    assert (repo / ".git").is_dir()
    assert sorted(p.name for p in (repo / ".github" / "workflows").iterdir()) == ["caller.yml", "reusable-go-ci.yml"]
    assert (repo / ".github" / "actions" / "setup-go-cached" / "action.yml").is_file()
    only = cicdkit.sandbox(lesson, tmp_path / "one", [lesson / "workflows" / "caller.yml"])
    assert [p.name for p in (only / ".github" / "workflows").iterdir()] == ["caller.yml"]


def test_actionlint_lesson_runs_in_the_sandbox(on_path, tmp_path):
    on_path.add("actionlint", RECORD + 'ls .github/workflows >>"$STUB_LOG"; echo "x.yml:1:1: bad"; exit 1\n')
    out = cicdkit.actionlint_lesson(ANATOMY)
    assert out.returncode == 1 and out.stdout == "x.yml:1:1: bad\n"
    log = logged(tmp_path)
    assert log[1:] == ["-no-color", "-oneline", "ci.yml"]
    assert not Path(log[0]).exists(), "the sandbox is removed afterwards"


def test_shellcheck_passes_the_scripts(on_path, tmp_path):
    on_path.add("shellcheck", RECORD + "exit 0\n")
    out = cicdkit.shellcheck(Path("a.sh"), Path("b.sh"))
    assert out.returncode == 0
    assert logged(tmp_path)[1:] == ["--severity=style", "a.sh", "b.sh"]


@pytest.mark.parametrize("crds,extra", [
    (False, []),
    (True, ["-schema-location", "default", "-schema-location", cicdkit.CRD_CATALOG]),
])
def test_kubeconform_arguments_and_stdin(on_path, tmp_path, crds, extra):
    on_path.add("kubeconform", RECORD + 'cat >>"$STUB_LOG"; echo "Summary: 1 resource found"\n')
    assert cicdkit.kubeconform("kind: Namespace\n", crds=crds) == "Summary: 1 resource found\n"
    assert logged(tmp_path)[1:] == ["-strict", "-summary", "-kubernetes-version", cicdkit.KUBE_VERSION, *extra, "-",
                                    "kind: Namespace"]


def test_kustomize_build(on_path, tmp_path):
    on_path.add("kustomize", RECORD + 'echo "kind: Service"\n')
    assert cicdkit.kustomize_build(Path("overlay")) == "kind: Service\n"
    assert logged(tmp_path)[1:] == ["build", "overlay"]


def test_wait_established_asks_again_while_the_crd_has_no_conditions(on_path, tmp_path):
    # the answers of an API server right after `kubectl apply`: no status, no conditions yet, not established, established
    answers = ['{}', '{"status": {"conditions": null}}',
               '{"status": {"conditions": [{"type": "NamesAccepted", "status": "True"}, {"type": "Established", "status": "False"}]}}',
               '{"status": {"conditions": [{"type": "Established", "status": "True"}]}}']
    for i, answer in enumerate(answers, 1):
        (tmp_path / f"answer{i}").write_text(answer)
    on_path.add("kubectl", 'printf "%s\\n" "$*" >>"$STUB_LOG"; cat "$(dirname "$STUB_LOG")/answer$(wc -l <"$STUB_LOG" | tr -d " ")"\n')
    cicdkit.wait_established("apps.example.com", interval=0)
    assert logged(tmp_path) == ["get crd/apps.example.com -o json"] * 4


def test_wait_established_names_the_crd_when_it_never_comes(on_path):
    on_path.add("kubectl", "echo '{}'\n")
    with pytest.raises(AssertionError, match="waiting for crd/apps.example.com to be Established"):
        cicdkit.wait_established("apps.example.com", timeout=0.2, interval=0.05)


def test_kustomize_failure_raises_with_the_output(on_path):
    on_path.add("kustomize", 'echo "no kustomization" >&2; exit 1\n')
    with pytest.raises(AssertionError, match="no kustomization"):
        cicdkit.kustomize_build(Path("missing"))


def test_wait_until_returns_the_first_truthy_value(monkeypatch):
    values = iter([None, 0, "ready"])
    sleeps = []
    monkeypatch.setattr(time, "sleep", sleeps.append)
    assert cicdkit.wait_until(lambda: next(values), timeout=60, interval=3) == "ready"
    assert sleeps == [3, 3]


def test_wait_until_times_out_with_the_last_value(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    with pytest.raises(AssertionError, match=r"timed out after 0s waiting for pods; last value: \[\]"):
        cicdkit.wait_until(lambda: [], timeout=0.05, what="pods")


def run_lint_lesson(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(LINT_LESSON), *argv])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(LINT_LESSON), run_name="__main__")
    return done.value.code


def test_lint_lesson_reports_a_clean_lesson_and_its_notes(on_path, monkeypatch, capsys):
    on_path.add("actionlint", "exit 0\n")
    assert run_lint_lesson(monkeypatch, str(ANATOMY)) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "actionlint: 1 workflow(s) clean"
    assert out[1:] == ["note: ci.yml: job build grants write it does not need: ['packages']"]


def test_lint_lesson_prints_actionlint_findings(on_path, monkeypatch, capsys, tmp_path):
    on_path.add("actionlint", 'echo "ci.yml:3:1: unknown key"; exit 1\n')
    monkeypatch.chdir(ANATOMY)
    assert run_lint_lesson(monkeypatch) == 1
    assert capsys.readouterr().out.splitlines()[0] == "ci.yml:3:1: unknown key"


@pytest.mark.parametrize("script,untrusted", [
    ("echo ${{ github.event.issue.title }}", True),
    ("echo ${{ format('{0}', github.event.issue.title) }}", True),           # inside a function call
    ("echo '${{ toJSON(github.event.pull_request.body) }}'", True),
    ("echo ${{ inputs.ref || github.head_ref }}", True),                     # not the first operand
    ("git checkout ${{ github.event.workflow_run.head_branch }}", True),
    ("echo ${{ github.event.pull_request.number }}", False),
    ("echo ${{ github.sha }} github.event.issue.title", False),              # outside the expression
])
def test_untrusted_text_is_found_anywhere_in_an_expression(script, untrusted):
    wf = {"permissions": {}, "concurrency": "x", "jobs": {"j": {"runs-on": "ubuntu-24.04", "timeout-minutes": 5,
                                                                "steps": [{"run": script}]}}}
    expected = ["job j expands untrusted event text inside run: (use env: instead)"] if untrusted else []
    assert cicdkit.rule_problems(wf) == expected
