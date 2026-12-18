"""Stand-in terraform, tofu, tflint and docker commands for the terraform/_lib unit tests.

Author: Animesh Kumar Dubey

Each stand-in records its arguments, working directory, stdin and the TF_* and PWD
variables it was given, and answers from files a test writes, keyed by the
command and its first two (or first one) arguments (slashes read as _). ``docker run`` of the Moto
image starts a tiny HTTP server on the published port, so ``moto_server`` can be
tested end to end without Docker.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

STAND_IN = r'''#!{python}
import json, os, subprocess, sys
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
state = Path(os.environ["STUB_DIR"])
stdin = sys.stdin.read() if args[-1:] == ["-"] else ""
env = {{k: v for k, v in os.environ.items() if k.startswith("TF_") or k in ("PWD", "CHECKPOINT_DISABLE")}}
with open(state / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"tool": name, "args": args, "cwd": os.getcwd(), "env": env, "stdin": stdin}}) + "\n")

if name == "docker" and args[:1] == ["run"] and "-p" in args:
    port = int(args[args.index("-p") + 1].split(":")[1])
    server = ("import http.server, sys\n"
              "class H(http.server.BaseHTTPRequestHandler):\n"
              "    def log_message(self, *a): pass\n"
              "    def do_GET(self):\n"
              "        self.send_response(200 if self.path == '/moto-api/' else 404); self.end_headers()\n"
              "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()\n")
    p = subprocess.Popen([sys.executable, "-c", server, str(port)], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (state / "server.pid").write_text(str(p.pid))
    print("cid-moto")
    sys.exit(0)
if name == "docker" and args[:2] == ["rm", "-f"] and (state / "server.pid").exists():
    import signal
    os.kill(int((state / "server.pid").read_text()), signal.SIGTERM)

for key in ("-".join([name, *args[:2]]).replace("/", "_"), "-".join([name, *args[:1]]).replace("/", "_")):
    if (state / (key + ".rc")).exists():
        break
for ext, stream in ((".out", sys.stdout), (".err", sys.stderr)):
    f = state / (key + ext)
    if f.exists():
        stream.write(f.read_text())
rc = state / (key + ".rc")
sys.exit(int(rc.read_text()) if rc.exists() else 0)
'''


class StandIns:
    def __init__(self, root: Path):
        self.dir = root
        self.bin = root / "bin"
        self.bin.mkdir(parents=True)
        for tool in ("terraform", "tofu", "tflint", "docker"):
            p = self.bin / tool
            p.write_text(STAND_IN.format(python=sys.executable))
            p.chmod(0o755)

    def answer(self, key: str, out: str = "", rc: int = 0, err: str = "") -> None:
        key = key.replace("/", "_")  # keys may hold paths; the stand-in looks them up the same way
        (self.dir / f"{key}.out").write_text(out)
        (self.dir / f"{key}.err").write_text(err)
        (self.dir / f"{key}.rc").write_text(str(rc))

    def calls(self) -> list[dict]:
        log = self.dir / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def argv(self) -> list[list[str]]:
        return [[c["tool"], *c["args"]] for c in self.calls()]


@pytest.fixture
def tools(tmp_path, monkeypatch):
    s = StandIns(tmp_path / "stand-ins")
    monkeypatch.setenv("STUB_DIR", str(s.dir))
    monkeypatch.setenv("PATH", f"{s.bin}{os.pathsep}{os.environ['PATH']}")
    return s
