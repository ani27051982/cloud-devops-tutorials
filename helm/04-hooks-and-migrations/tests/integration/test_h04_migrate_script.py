"""Integration test for the hooks lesson's migration script against a real PostgreSQL 17 container.

Author: Animesh Kumar Dubey

Runs the exact migrate.sh the hook Job runs, in the same postgres:17.12 image,
so idempotency and the all-or-nothing transaction are proven without a cluster.
"""

import shutil
import uuid
from pathlib import Path

from testkit import docker_run, need, sh

LESSON = Path(__file__).resolve().parents[2]
ORDERS = LESSON / "charts" / "orders"
IMAGE = "postgres:17.12"
PG = {"PGUSER": "orders", "PGPASSWORD": "orders-test", "PGDATABASE": "orders", "PGHOST": "127.0.0.1"}


def migrate(db: str, folder: Path, check: bool = True):
    args = ["docker", "run", "--rm", "--network", f"container:{db}", "-v", f"{folder}:/migrations:ro"]
    for k, v in PG.items():
        args += ["-e", f"{k}={v}"]
    return sh([*args, IMAGE, "sh", "/migrations/migrate.sh"], check=check, timeout=300)


def psql(db: str, query: str) -> str:
    return sh(["docker", "exec", db, "psql", "-U", "orders", "-d", "orders", "-tAq", "-c", query]).stdout.strip()


def test_migrations_apply_once_and_a_failing_file_changes_nothing(tmp_path):
    need("docker")
    folder = tmp_path / "migrations"
    folder.mkdir()
    shutil.copy(ORDERS / "files" / "migrate.sh", folder)
    for f in sorted((ORDERS / "migrations").glob("*.sql")):
        shutil.copy(f, folder)
    folder.chmod(0o755)
    env = {"POSTGRES_USER": "orders", "POSTGRES_PASSWORD": PG["PGPASSWORD"], "POSTGRES_DB": "orders"}
    with docker_run(IMAGE, env=env, name=f"h04-pg-{uuid.uuid4().hex[:6]}") as db:
        first = migrate(db["name"], folder)
        assert "applied 001_create_orders" in first.stdout
        assert "migrations: 2 applied, 0 already present" in first.stdout
        assert psql(db["name"], "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations") == \
            "001_create_orders,002_orders_created_at_index"

        again = migrate(db["name"], folder)
        assert "migrations: 0 applied, 2 already present" in again.stdout

        (folder / "003_half_done.sql").write_text(
            "CREATE TABLE half_done (id INT);\nSELECT 1 / 0;\n")
        bad = migrate(db["name"], folder, check=False)
        assert bad.returncode != 0 and "division by zero" in bad.stderr
        assert psql(db["name"], "SELECT to_regclass('public.half_done') IS NULL") == "t", "the table must be rolled back"
        assert psql(db["name"], "SELECT count(*) FROM schema_migrations WHERE version = '003_half_done'") == "0"

        (folder / "003_half_done.sql").write_text("CREATE TABLE half_done (id INT);\n")
        fixed = migrate(db["name"], folder)
        assert "migrations: 1 applied, 2 already present" in fixed.stdout
