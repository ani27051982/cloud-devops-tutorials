"""Lesson 04 integration: S3 state on Moto, the native lock file, and terraform_remote_state.

Author: Animesh Kumar Dubey

One Moto container per session (fixture ``moto`` in terraform/conftest.py). The test plays two
engineers: A applies the app with a slow step; while A holds the lock, B's apply with
``-lock-timeout=0s`` fails and B's apply with a 3-minute lock timeout waits, then succeeds.
"""

import json
import time
from pathlib import Path

import tfkit

LESSON = Path(__file__).resolve().parents[2]
BUCKET = "cdt-tfstate"


def _stack(root: Path, name: str, endpoint: str) -> tfkit.TF:
    tfkit.write_tfbackend(root / "moto.s3.tfbackend", endpoint)
    tf = tfkit.TF(root / name, env={"TF_VAR_aws_endpoint": endpoint})
    if name == "bootstrap":
        tf.init()
    else:
        tf.init("-backend-config=../moto.s3.tfbackend")
    return tf


def _head(endpoint: str, key: str) -> bool:
    return tfkit.aws_cli(endpoint, "s3api", "head-object", "--bucket", BUCKET, "--key", key, check=False).returncode == 0


def _wait_for(path: Path, proc, timeout: float = 240) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        if proc.poll() is not None:
            raise AssertionError(f"apply A ended before taking the lock:\n{proc.stdout.read()}")
        time.sleep(0.5)
    raise AssertionError(f"{path} did not appear in {timeout}s")


def test_remote_state_versioning_lock_and_remote_state_data(moto, workdir):
    root = workdir(LESSON, "a")

    # 1. Bootstrap the bucket with local state.
    boot = _stack(root, "bootstrap", moto)
    boot.apply()
    assert boot.outputs()["state_bucket"] == BUCKET
    assert (root / "bootstrap/terraform.tfstate").exists(), "the bootstrap keeps its own state local"

    # 2. network: state in S3, nothing local but the backend pointer in .terraform/.
    net = _stack(root, "network", moto)
    net.apply()
    assert not (root / "network/terraform.tfstate").exists()
    pulled = json.loads(net.run("state", "pull").stdout)
    assert pulled["outputs"]["vpc_id"]["value"].startswith("vpc-")
    assert _head(moto, "network/terraform.tfstate")
    assert not _head(moto, "network/terraform.tfstate.tflock"), "lock file is gone after apply"

    # A second write is a second object version: rollback material.
    net.apply("-var", 'subnets={"us-east-1a"="10.40.1.0/24","us-east-1b"="10.40.2.0/24","us-east-1c"="10.40.3.0/24"}')
    versions = json.loads(tfkit.aws_cli(moto, "s3api", "list-object-versions", "--bucket", BUCKET,
                                        "--prefix", "network/terraform.tfstate").stdout)
    state_versions = [v for v in versions.get("Versions", []) if v["Key"] == "network/terraform.tfstate"]
    assert len(state_versions) >= 2

    # 3. app reads network's outputs through terraform_remote_state.
    app = _stack(root, "app", moto)
    app.apply()
    out = app.outputs()
    assert out["vpc_id"] == pulled["outputs"]["vpc_id"]["value"]
    assert out["subnet_count"] == 3
    assert out["security_group_id"].startswith("sg-")

    # 4. Engineer B has their own checkout of app, same backend.
    root_b = workdir(LESSON, "b")
    app_b = _stack(root_b, "app", moto)

    a = app.popen("apply", "-input=false", "-no-color", "-auto-approve", "-var", "apply_delay_seconds=45")
    try:
        _wait_for(root / "app/.apply-in-progress", a)
        assert _head(moto, "app/terraform.tfstate.tflock"), "A holds the lock: the .tflock object exists"

        refused = app_b.apply("-lock-timeout=0s", "-var", "apply_delay_seconds=45", check=False)
        text = tfkit.flat(refused.stdout + refused.stderr)
        assert refused.returncode != 0
        assert "Error acquiring the state lock" in text, text
        assert "Lock Info:" in text and "OperationTypeApply" in text, text

        waiting = app_b.popen("apply", "-input=false", "-no-color", "-auto-approve", "-lock-timeout=180s",
                              "-var", "apply_delay_seconds=45")
        a_out, _ = a.communicate(timeout=300)
        assert a.returncode == 0, a_out
        b_out, _ = waiting.communicate(timeout=300)
        assert waiting.returncode == 0, b_out
        assert "No changes." in b_out, "B waited for A, then saw A's result instead of redoing it"
    finally:
        if a.poll() is None:
            a.kill()
    assert not _head(moto, "app/terraform.tfstate.tflock")

    # 5. Tear down in dependency order: app, then network.
    app.destroy()
    net.destroy()
    assert json.loads(net.run("state", "pull").stdout)["resources"] == []
