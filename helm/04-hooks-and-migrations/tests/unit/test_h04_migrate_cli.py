"""The hook's migrate.sh, run with stand-in pg_isready, psql and sleep: every branch, no database.

Author: Animesh Kumar Dubey

The integration test runs the same script against PostgreSQL 17. Here a small
stand-in ``psql`` keeps schema_migrations in a JSON file and records every call,
so the waiting loop, the name check, the skip of applied files and a failing
file are each shown on their own. The script is POSIX sh; it is run with bash
here so the coverage trace sees it (it is also run with sh once, unchanged).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

LESSON = Path(__file__).resolve().parents[2]
SCRIPT = LESSON / "charts" / "orders" / "files" / "migrate.sh"
MIGRATIONS = LESSON / "charts" / "orders" / "migrations"

PSQL = r'''#!{python}
import json, os, re, sys
from pathlib import Path

state = Path(os.environ["FAKE_PG"])
db = json.loads(state.read_text()) if state.exists() else {{"tables": [], "versions": [], "calls": []}}
args = sys.argv[1:]
db["calls"].append(args)
sql = args[args.index("-c") + 1] if "-c" in args else ""
rc = 0
if sql.startswith("CREATE TABLE IF NOT EXISTS schema_migrations"):
    db["tables"] = sorted(set(db["tables"]) | {{"schema_migrations"}})
elif sql.startswith("SELECT 1 FROM schema_migrations"):
    assert "schema_migrations" in db["tables"], "table missing"
    version = re.search(r"version = '([^']*)'", sql).group(1)
    if version in db["versions"]:
        print("1")
elif "-f" in args:
    assert "--single-transaction" in args and "ON_ERROR_STOP=1" in args
    body = Path(args[args.index("-f") + 1]).read_text()
    if "1 / 0" in body:
        print("psql:file:2: ERROR:  division by zero", file=sys.stderr)
        rc = 3
    else:
        db["versions"].append(re.search(r"VALUES \('([^']*)'\)", sql).group(1))
state.write_text(json.dumps(db))
sys.exit(rc)
'''

PG_ISREADY = r'''#!/usr/bin/env bash
n=$(cat "$FAKE_PG.waits" 2>/dev/null || echo 0)
echo $((n + 1)) > "$FAKE_PG.waits"
[ "$n" -ge "${NOT_READY_FOR:-0}" ]
'''

SLEEP = r'''#!/usr/bin/env bash
echo "$1" >> "$FAKE_PG.sleeps"
'''


class Pg:
    def __init__(self, root: Path):
        self.root = root
        self.state = root / "pg.json"
        self.bin = root / "bin"
        self.bin.mkdir()
        for name, body in (("psql", PSQL.format(python=sys.executable)), ("pg_isready", PG_ISREADY),
                           ("sleep", SLEEP)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.migrations = root / "migrations"
        self.migrations.mkdir()

    def add(self, *files: Path) -> None:
        for f in files:
            shutil.copy(f, self.migrations)

    def run(self, shell: str = "bash", **env) -> subprocess.CompletedProcess:
        full = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_PG": str(self.state),
                "MIGRATIONS_DIR": str(self.migrations), **env}
        return subprocess.run([shell, str(SCRIPT)], env=full, text=True, capture_output=True, timeout=60)

    @property
    def db(self) -> dict:
        return json.loads(self.state.read_text())

    def sleeps(self) -> list[str]:
        p = Path(f"{self.state}.sleeps")
        return p.read_text().split() if p.exists() else []


@pytest.fixture
def pg(tmp_path):
    return Pg(tmp_path)


def test_applies_each_file_once_in_name_order(pg):
    pg.add(*sorted(MIGRATIONS.glob("*.sql")))
    first = pg.run()
    assert first.returncode == 0, first.stderr
    assert first.stdout.splitlines() == ["applied 001_create_orders", "applied 002_orders_created_at_index",
                                         "migrations: 2 applied, 0 already present"]
    assert pg.db["versions"] == ["001_create_orders", "002_orders_created_at_index"]
    assert pg.sleeps() == []

    again = pg.run()
    assert again.stdout == "migrations: 0 applied, 2 already present\n"
    assert pg.db["versions"] == ["001_create_orders", "002_orders_created_at_index"]


def test_each_file_runs_in_one_transaction_with_its_bookkeeping_row(pg):
    pg.add(MIGRATIONS / "001_create_orders.sql")
    assert pg.run().returncode == 0
    create, check, apply = pg.db["calls"]
    assert create[:4] == ["-v", "ON_ERROR_STOP=1", "-q", "-c"]
    assert check == ["-tAq", "-c", "SELECT 1 FROM schema_migrations WHERE version = '001_create_orders'"]
    assert apply == ["-v", "ON_ERROR_STOP=1", "-q", "--single-transaction", "-f",
                     str(pg.migrations / "001_create_orders.sql"),
                     "-c", "INSERT INTO schema_migrations (version) VALUES ('001_create_orders')"]


def test_waits_for_the_database(pg):
    pg.add(MIGRATIONS / "001_create_orders.sql")
    p = pg.run(NOT_READY_FOR="3")
    assert p.returncode == 0, p.stderr
    assert pg.sleeps() == ["2", "2", "2"]
    assert "migrations: 1 applied" in p.stdout


@pytest.mark.parametrize("env, where", [({"PGHOST": "db.orders", "PGPORT": "5433"}, "db.orders:5433"),
                                        ({}, "local:5432")])
def test_gives_up_after_two_minutes(pg, monkeypatch, env, where):
    monkeypatch.delenv("PGHOST", raising=False)
    monkeypatch.delenv("PGPORT", raising=False)
    p = pg.run(NOT_READY_FOR="1000", **env)
    assert p.returncode == 1
    assert p.stderr == f"database {where} not ready after 120 s\n"
    assert len(pg.sleeps()) == 59 and not pg.state.exists()


def test_refuses_a_migration_name_that_could_break_the_sql(pg):
    pg.add(MIGRATIONS / "001_create_orders.sql")
    (pg.migrations / "002_x';drop.sql").write_text("SELECT 1;\n")
    p = pg.run()
    assert p.returncode == 1
    assert p.stderr == "refusing migration name '002_x';drop' (letters, digits and _ only)\n"
    assert pg.db["versions"] == ["001_create_orders"]


def test_a_failing_file_stops_the_run_and_is_not_recorded(pg):
    pg.add(MIGRATIONS / "001_create_orders.sql")
    (pg.migrations / "002_half_done.sql").write_text("CREATE TABLE half_done (id INT);\nSELECT 1 / 0;\n")
    (pg.migrations / "003_later.sql").write_text("SELECT 1;\n")
    p = pg.run()
    assert p.returncode == 3 and "division by zero" in p.stderr
    assert p.stdout == "applied 001_create_orders\n"
    assert pg.db["versions"] == ["001_create_orders"]


def test_an_empty_folder_applies_nothing(pg):
    p = pg.run()
    assert p.returncode == 0 and p.stdout == "migrations: 0 applied, 0 already present\n"


def test_runs_unchanged_under_posix_sh(pg):
    pg.add(*sorted(MIGRATIONS.glob("*.sql")))
    p = pg.run(shell="sh")
    assert p.returncode == 0, p.stderr
    assert p.stdout.endswith("migrations: 2 applied, 0 already present\n")
