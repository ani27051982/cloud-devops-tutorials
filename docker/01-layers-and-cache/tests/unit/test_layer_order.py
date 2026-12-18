"""Static rules for layer order: dependencies before code, metadata last, one context-wide COPY is a smell.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

from dockerlib import ORDERS, exec_form, instructions, is_exact_tag

LESSON = Path(__file__).resolve().parents[2]
FAST, SLOW = LESSON / "Dockerfile.fast", LESSON / "Dockerfile.slow"


def index(ins, keyword, startswith=""):
    return next(i for i, (k, a) in enumerate(ins) if k == keyword and a.startswith(startswith))


def test_fast_copies_requirements_before_installing_and_code_after():
    ins = instructions(FAST)
    req, install, code = index(ins, "COPY", "requirements.txt"), index(ins, "RUN", "pip install"), \
        index(ins, "COPY", "orders/")
    assert req < install < code


def test_fast_declares_version_after_the_expensive_steps():
    ins = instructions(FAST)
    assert index(ins, "ARG", "VERSION") > index(ins, "RUN", "pip install")


def test_fast_never_copies_the_whole_context():
    assert not [a for k, a in instructions(FAST) if k == "COPY" and a.split()[0] == "."]


def test_slow_is_the_counterexample():
    ins = instructions(SLOW)
    assert ("COPY", ". .") in ins
    assert index(ins, "ARG", "VERSION") < index(ins, "RUN", "pip install")


def test_both_pin_the_base_and_use_exec_form():
    for path in (FAST, SLOW):
        ins = instructions(path)
        assert is_exact_tag(ins[0][1])
        assert exec_form([a for k, a in ins if k == "ENTRYPOINT"][0])


def test_context_ignores_what_the_image_does_not_need():
    ignored = (ORDERS / "python" / ".dockerignore").read_text().splitlines()
    for pattern in ("tests", "**/__pycache__", ".pytest_cache", "requirements-test.txt"):
        assert pattern in ignored, f"{pattern} would be sent to the builder and could bust COPY . ."
