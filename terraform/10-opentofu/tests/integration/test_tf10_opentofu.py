"""Lesson 10 integration: the same configuration under Terraform and OpenTofu; state encryption.

Author: Animesh Kumar Dubey

Needs the `tofu` binary (installed by opentofu/setup-opentofu in CI); skipped locally without it.
"""

import json
import secrets
from pathlib import Path

from testkit import need

import tfkit

LESSON = Path(__file__).resolve().parents[2]


def _passphrase() -> str:
    return "pp-" + secrets.token_hex(16)


def test_terraform_writes_plain_state_and_ignores_the_tofu_file(workdir):
    tf = tfkit.TF(workdir(LESSON, name="terraform"))
    tf.init()
    tf.apply()
    state = json.loads((tf.cwd / "terraform.tfstate").read_text(encoding="utf-8"))
    assert "encrypted_data" not in state
    password = (tf.cwd / "out/db-password.txt").read_text(encoding="utf-8")
    assert password in json.dumps(state), "sensitive values are clear text in a Terraform state"
    tf.destroy()


def test_tofu_encrypts_state_and_plan_at_rest(workdir):
    need("tofu")
    passphrase = _passphrase()
    tofu = tfkit.TF(workdir(LESSON, name="tofu"), binary="tofu", env={"TF_VAR_state_passphrase": passphrase})
    tofu.init()

    tofu.run("plan", "-input=false", "-no-color", "-out=tfplan")
    assert (tofu.cwd / "tfplan").read_bytes()[:2] != b"PK", "a plain plan file is a zip archive"
    tofu.run("apply", "-input=false", "-no-color", "tfplan")

    raw = (tofu.cwd / "terraform.tfstate").read_text(encoding="utf-8")
    state = json.loads(raw)
    assert "encrypted_data" in state and "resources" not in state
    password = (tofu.cwd / "out/db-password.txt").read_text(encoding="utf-8")
    server = tofu.outputs()["server_name"]
    assert password not in raw and server not in raw, "nothing readable at rest"
    assert server.startswith("orders-dev-"), "with the passphrase, OpenTofu reads it normally"

    wrong = tofu.run("plan", "-input=false", "-no-color", check=False,
                     env={"TF_VAR_state_passphrase": _passphrase()})
    assert wrong.returncode != 0, "a wrong passphrase cannot decrypt the state"

    # Terraform cannot read an encrypted state: migrating back means decrypting with OpenTofu first.
    tf = tfkit.TF(workdir(LESSON, name="terraform-reads-tofu-state"))
    tf.init()
    (tf.cwd / "terraform.tfstate").write_text(raw, encoding="utf-8")
    p = tf.run("state", "list", check=False)
    assert p.returncode != 0 or not p.stdout.strip(), "Terraform must not see the encrypted resources"

    tofu.destroy()


def test_tofu_refuses_a_passphrase_that_is_too_short(workdir):
    need("tofu")
    tofu = tfkit.TF(workdir(LESSON, name="tofu-no-pass"), binary="tofu", env={"TF_VAR_state_passphrase": "short"})
    tfkit.require_registry("tofu")
    # Depending on the version the validation fires in init (early evaluation) or in plan.
    p = tofu.run("init", "-input=false", "-no-color", check=False)
    if p.returncode == 0:
        p = tofu.run("plan", "-input=false", "-no-color", check=False)
    assert p.returncode != 0
    text = tfkit.flat(p.stdout + p.stderr)
    # Our validation or OpenTofu's own PBKDF2 check, whichever runs first.
    assert "at least 16 characters" in text or "minimum 16 characters" in text, text
