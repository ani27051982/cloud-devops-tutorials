"""Static rules every Terraform lesson follows, checked offline with python-hcl2 and ``terraform fmt``.

Author: Animesh Kumar Dubey

A lesson's unit test calls ``assert_lesson_rules(LESSON)``. A "configuration" is any folder
that holds ``*.tf`` (or ``*.tofu``) files. The rules:

1. ``terraform fmt -check -recursive`` is clean (the formatter is the style guide).
2. Every configuration has a ``terraform`` block with ``required_version`` and
   ``required_providers``; every provider it uses is declared with ``source`` and ``version``.
3. Root configurations pin providers exactly (``"2.5.3"``) because no lock file is committed;
   reusable modules (anything under a ``modules/`` folder) declare a floor (``">= 2.5"``) and
   leave the exact choice to the root, and never configure a ``provider`` block.
4. Every variable has a description and a type, and every non-boolean variable a validation.
5. Every output has a description.
6. No credentials in code: ``access_key``/``secret_key``/``token``/``password``-like attributes
   may only hold Moto's dummy value ``"test"``, and nothing looks like an AWS key id.

Folders listed in ``deliberately_bad`` (lesson 07's ``bad/``) are skipped by rules 2-5.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

import hcl2

from testkit import need, sh

BUILTIN_PROVIDERS = {"terraform"}  # terraform_data, terraform_remote_state
EXACT = re.compile(r"^=?\s*\d+\.\d+\.\d+$")
FLOOR = re.compile(r"^>=\s*\d+\.\d+(\.\d+)?(\s*,\s*<\s*\d+\.\d+(\.\d+)?)?$")
SECRET_KEYS = re.compile(r"(^|_)(access_key|secret_key|secret|password|token|passphrase)$")
AWS_KEY_ID = re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")
SKIP_DIRS = {".terraform", "tests", "docs", "__pycache__", "terraform.tfstate.d", "out"}


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def _clean(v: Any) -> Any:
    """python-hcl2 keeps quotes and ``${}``; strip them so values read like HCL."""
    if isinstance(v, dict):
        return {_unquote(k): _clean(x) for k, x in v.items() if k != "__is_block__" and not k.startswith("__")}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, str):
        return _unquote(v)
    return v


def _unquote(s: str) -> str:
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    if s.startswith("${") and s.endswith("}"):
        return s[2:-1]
    return s


def load(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return _clean(hcl2.load(f))


def config_dirs(root: Path) -> list[Path]:
    """Every folder under ``root`` that holds Terraform files (one configuration each)."""
    dirs = set()
    for p in [*root.rglob("*.tf"), *root.rglob("*.tofu")]:
        if not SKIP_DIRS.intersection(p.relative_to(root).parts):
            dirs.add(p.parent)
    return sorted(dirs)


def merged(config_dir: Path) -> dict[str, list]:
    """All top-level blocks of one configuration, merged across its files."""
    out: dict[str, list] = {}
    for f in sorted([*config_dir.glob("*.tf"), *config_dir.glob("*.tofu")]):
        for key, blocks in load(f).items():
            out.setdefault(key, []).extend(blocks)
    return out


def labelled(blocks: list[dict]) -> Iterator[tuple[str, dict]]:
    """``variable "x" {}`` parses as ``[{"x": {...}}]``; yield ``("x", {...})``."""
    for b in blocks:
        for name, body in b.items():
            yield name, body


def resources(cfg: dict, kind: str = "resource") -> Iterator[tuple[str, str, dict]]:
    for b in cfg.get(kind, []):
        for rtype, named in b.items():
            for name, body in named.items():
                yield rtype, name, body


def required_providers(cfg: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for tb in cfg.get("terraform", []):
        for rp in tb.get("required_providers", []):
            out.update({k: v for k, v in rp.items() if isinstance(v, dict)})
    return out


def used_providers(cfg: dict) -> set[str]:
    used = set()
    for kind in ("resource", "data", "ephemeral"):
        for rtype, _, body in resources(cfg, kind):
            used.add(str(body.get("provider", rtype.split("_")[0])).split(".")[0])
    for b in cfg.get("provider", []):
        used.update(b)
    return used - BUILTIN_PROVIDERS


def is_module(config_dir: Path) -> bool:
    return "modules" in config_dir.parts


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------
def _walk(v: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(v, dict):
        for k, x in v.items():
            yield from _walk(x, f"{path}.{k}" if path else k)
    elif isinstance(v, list):
        for x in v:
            yield from _walk(x, path)
    else:
        yield path, v


def violations(lesson: Path, deliberately_bad: tuple[str, ...] = ()) -> list[str]:
    problems: list[str] = []
    bad = [lesson / b for b in deliberately_bad]
    for d in config_dirs(lesson):
        rel = d.relative_to(lesson).as_posix() or "."
        cfg = merged(d)
        # 6. credentials (checked everywhere, the bad examples included)
        for f in [*d.glob("*.tf"), *d.glob("*.tofu"), *d.glob("*.tfbackend"), *d.glob("*.tfvars")]:
            if AWS_KEY_ID.search(f.read_text(encoding="utf-8")):
                problems.append(f"{rel}/{f.name}: looks like an AWS access key id")
        for f in d.glob("*.tfbackend"):
            for m in re.finditer(r"^\s*(\w+)\s*=\s*\"([^\"]*)\"", f.read_text(encoding="utf-8"), re.M):
                if SECRET_KEYS.search(m.group(1)) and m.group(2) != "test":
                    problems.append(f"{rel}/{f.name}: {m.group(1)} must be Moto's dummy \"test\"")
        for path, value in _walk(cfg):
            leaf = path.rsplit(".", 1)[-1]
            if SECRET_KEYS.search(leaf) and isinstance(value, str) and not _is_expression(value) and value != "test":
                problems.append(f"{rel}: {path} is a literal secret (only Moto's \"test\" is allowed)")
        if any(d == b or b in d.parents for b in bad):
            continue
        # 2-3. versions and pins
        tblocks = cfg.get("terraform", [])
        if not any("required_version" in t for t in tblocks):
            problems.append(f"{rel}: no required_version")
        req = required_providers(cfg)
        for p in sorted(used_providers(cfg)):
            if p not in req:
                problems.append(f"{rel}: provider {p} is used but not in required_providers")
        for name, spec in req.items():
            version = str(spec.get("version", ""))
            if not spec.get("source"):
                problems.append(f"{rel}: provider {name} has no source")
            if is_module(d.relative_to(lesson)):
                if not FLOOR.match(version):
                    problems.append(f"{rel}: module provider {name} should declare a floor like \">= 2.5\", not {version!r}")
            elif not EXACT.match(version):
                problems.append(f"{rel}: root provider {name} must be pinned exactly (x.y.z), not {version!r}")
        if is_module(d.relative_to(lesson)) and cfg.get("provider"):
            problems.append(f"{rel}: a reusable module must not configure provider blocks")
        # 4. variables
        for name, body in labelled(cfg.get("variable", [])):
            if not str(body.get("description", "")).strip():
                problems.append(f"{rel}: variable {name} has no description")
            vtype = str(body.get("type", ""))
            if not vtype:
                problems.append(f"{rel}: variable {name} has no type")
            if vtype != "bool" and not body.get("validation"):
                problems.append(f"{rel}: variable {name} has no validation block")
        # 5. outputs
        for name, body in labelled(cfg.get("output", [])):
            if not str(body.get("description", "")).strip():
                problems.append(f"{rel}: output {name} has no description")
    return problems


def _is_expression(value: str) -> bool:
    return bool(re.match(r"^(var|local|data|module|ephemeral|random_|terraform_)\S*\.", value)) or "${" in value


def assert_lesson_rules(lesson: Path, deliberately_bad: tuple[str, ...] = ()) -> None:
    problems = violations(lesson, deliberately_bad)
    assert not problems, "\n".join(problems)


def assert_fmt_clean(path: Path) -> None:
    """``terraform fmt -check -recursive``: exit 3 lists the files that are not formatted."""
    need("terraform")
    p = sh(["terraform", "fmt", "-check", "-recursive", "-diff", str(path)], check=False, timeout=120,
           env={"PWD": str(path)})
    assert p.returncode == 0, f"terraform fmt would change:\n{p.stdout}{p.stderr}"


def headers_ok(lesson: Path) -> list[str]:
    """Every file that allows comments starts with a header naming its author."""
    missing = []
    patterns = ["*.tf", "*.tofu", "*.tfvars", "*.tfbackend", "*.hcl", "*.rego", "*.py", "Makefile", "*.yaml", "*.yml"]
    for pat in patterns:
        for f in lesson.rglob(pat):
            if SKIP_DIRS.intersection(f.relative_to(lesson).parts) - {"tests", "docs"}:
                continue
            if "golden" in f.parts or f.name == "__init__.py":
                continue
            if "Author: Animesh Kumar Dubey" not in "".join(f.read_text(encoding="utf-8").splitlines(True)[:12]):
                missing.append(f.relative_to(lesson).as_posix())
    return sorted(missing)


def inventory(lesson: Path) -> dict:
    """What each configuration declares, for an offline regression golden.

    A renamed resource, a new variable or a changed pin shows up as a reviewable diff
    even on a machine that cannot run ``terraform init``.
    """
    out = {}
    for d in config_dirs(lesson):
        cfg = merged(d)
        res = []
        for kind in ("resource", "data", "ephemeral"):
            for rtype, name, body in resources(cfg, kind):
                meta = [m for m in ("count", "for_each") if m in body]
                lc = body.get("lifecycle", [{}])[0] if body.get("lifecycle") else {}
                prefix = "" if kind == "resource" else f"{kind}."
                res.append(f"{prefix}{rtype}.{name}" + (f" [{', '.join(meta)}]" if meta else "")
                           + (f" lifecycle={sorted(lc)}" if lc else ""))
        out[d.relative_to(lesson).as_posix() or "."] = {
            "providers": {k: f"{v.get('source')} {v.get('version')}" for k, v in sorted(required_providers(cfg).items())},
            "resources": sorted(res),
            "modules": sorted(f"{n} <- {b.get('source')}" for n, b in labelled(cfg.get("module", []))),
            "variables": sorted(f"{n}: {b.get('type')}" + (" (sensitive)" if b.get("sensitive") else "")
                                for n, b in labelled(cfg.get("variable", []))),
            "outputs": sorted(n for n, _ in labelled(cfg.get("output", []))),
            "moved": len(cfg.get("moved", [])),
            "import": len(cfg.get("import", [])),
        }
    return out
