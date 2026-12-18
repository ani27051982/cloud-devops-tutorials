"""Lesson 06 integration: `terraform test` with mocks passes, catches a broken module, and agrees with Moto.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import tfkit

LESSON = Path(__file__).resolve().parents[2]
RUNS = 10  # 4 in unit, 5 in validation, 1 in overrides


def test_terraform_test_passes_with_mocks_and_no_endpoint(workdir):
    tf = tfkit.TF(workdir(LESSON) / "modules/artifact-bucket",
                  env={"AWS_ACCESS_KEY_ID": "", "AWS_SECRET_ACCESS_KEY": "", "AWS_PROFILE": ""})
    # tests/ is not copied by workdir(); terraform test needs it here.
    (tf.cwd / "tests").mkdir()
    for f in (LESSON / "modules/artifact-bucket/tests").glob("*.tftest.hcl"):
        (tf.cwd / "tests" / f.name).write_text(f.read_text())
    tf.init()
    p = tf.run("test", "-no-color")
    out = tfkit.flat(p.stdout)
    assert f"Success! {RUNS} passed, 0 failed." in out, out
    for name in ("prod_refuses_to_suspend_versioning", "another_account_and_a_fixed_arn"):
        assert re.search(rf"run \"{name}\"\.\.\. pass", out), name

    # Break the module: the tests must notice.
    main = tf.cwd / "main.tf"
    main.write_text(main.read_text().replace('sse_algorithm = "AES256"', 'sse_algorithm = "aws:kms"'))
    p = tf.run("test", "-no-color", check=False)
    out = tfkit.flat(p.stdout + p.stderr)
    assert p.returncode != 0
    assert "objects must be encrypted with AES256" in out
    assert f"{RUNS - 1} passed, 1 failed." in out


def test_the_module_against_moto_returns_what_the_mocks_promised(moto, workdir):
    tf = tfkit.TF(workdir(LESSON) / "examples/moto", env={"TF_VAR_aws_endpoint": moto})
    tf.init()
    tf.apply()
    out = tf.outputs()
    assert out == {"bucket_arn": "arn:aws:s3:::orders-artifacts-dev", "versioning_status": "Enabled",
                   "account_id": "123456789012"}

    code, text = tf.plan_exit("-var", "environment=prod", "-var", "versioning_enabled=false")
    assert code == 1 and "prod buckets must keep object versions" in text
    tf.destroy()
