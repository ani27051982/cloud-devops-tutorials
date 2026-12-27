#!/usr/bin/env python3
"""A small evaluator of GitHub Actions expressions, and a planner that says which jobs a run executes.

Author: Animesh Kumar Dubey

The tests use it to check the job graph of workflows/ci.yml without GitHub: given
the event (github context), the inputs and what each job produced, which jobs run,
which are skipped, and why. It implements the parts of the expression language the
lesson uses, with GitHub's rules:

* literals: 'strings' ('' escapes a quote), numbers, true, false, null;
* operators: ( ) ! == != < <= > >= && ||, property access a.b and a['b'];
* == and != compare strings case-insensitively and coerce mixed types to numbers;
* && and || return one of their operands (so `inputs.x || false` is a value);
* functions: success() failure() always() cancelled() contains() startsWith()
  endsWith() format() toJSON() fromJSON();
* a job `if:` without a status function means `success() && (<if>)`.

``admit`` models the workflow-level ``concurrency`` rule: which of several runs that arrive
while the first is still running finish, and which GitHub cancels.

Usage: python3 plan.py <workflow.yml> <context.json>   (prints the plan as JSON)
"""

from __future__ import annotations

import json
import math
import re
import sys
from typing import Any

TOKEN = re.compile(r"\s*(?:(?P<num>-?\d+(?:\.\d+)?)|(?P<str>'(?:[^']|'')*')|(?P<op>==|!=|<=|>=|&&|\|\||[!<>(),.\[\]])"
                   r"|(?P<id>[A-Za-z_][A-Za-z0-9_-]*))")
STATUS = ("success", "failure", "always", "cancelled")


def tokenize(expr: str) -> list[tuple[str, str]]:
    pos, out = 0, []
    expr = expr.strip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise SyntaxError(f"unexpected text at {pos}: {expr[pos:]!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        pos = m.end()
        while pos < len(expr) and expr[pos].isspace():
            pos += 1
    return out


def to_number(v: Any) -> float:
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip()) if v.strip() else 0.0
        except ValueError:
            return math.nan
    return math.nan


def truthy(v: Any) -> bool:
    if v is None or v is False or v == "":
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return not (v == 0 or math.isnan(v))
    return True


def equal(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.casefold() == b.casefold()
    if type(a) is type(b) or (a is None and b is None):
        return a == b
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return False
    return to_number(a) == to_number(b)


def compare(a: Any, b: Any, op: str) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        x, y = a.casefold(), b.casefold()
    else:
        x, y = to_number(a), to_number(b)
    return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]


def as_string(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return str(v)


class Evaluator:
    def __init__(self, context: dict, status: dict | None = None):
        self.ctx = context
        self.status = status or {"success": True, "failure": False, "cancelled": False}

    def evaluate(self, expr: str) -> Any:
        expr = expr.strip()
        if expr.startswith("${{") and expr.endswith("}}"):
            expr = expr[3:-2]
        self.toks, self.i = tokenize(expr), 0
        value = self.or_()
        if self.i != len(self.toks):
            raise SyntaxError(f"unexpected {self.toks[self.i][1]!r}")
        return value

    def peek(self) -> str | None:
        return self.toks[self.i][1] if self.i < len(self.toks) else None

    def take(self, want: str | None = None) -> tuple[str, str]:
        tok = self.toks[self.i]
        if want is not None and tok[1] != want:
            raise SyntaxError(f"expected {want!r}, got {tok[1]!r}")
        self.i += 1
        return tok

    def or_(self):
        left = self.and_()
        while self.peek() == "||":
            self.take()
            right = self.and_()
            left = left if truthy(left) else right
        return left

    def and_(self):
        left = self.eq()
        while self.peek() == "&&":
            self.take()
            right = self.eq()
            left = right if truthy(left) else left
        return left

    def eq(self):
        left = self.cmp()
        while self.peek() in ("==", "!="):
            op = self.take()[1]
            right = self.cmp()
            left = equal(left, right) if op == "==" else not equal(left, right)
        return left

    def cmp(self):
        left = self.unary()
        while self.peek() in ("<", "<=", ">", ">="):
            op = self.take()[1]
            left = compare(left, self.unary(), op)
        return left

    def unary(self):
        if self.peek() == "!":
            self.take()
            return not truthy(self.unary())
        return self.postfix()

    def postfix(self):
        value = self.primary()
        while self.peek() in (".", "["):
            if self.take()[1] == ".":
                key = self.take()[1]
            else:
                key = self.or_()
                self.take("]")
            value = value.get(key) if isinstance(value, dict) else (
                value[int(key)] if isinstance(value, list) and str(key).isdigit() and int(key) < len(value) else None)
        return value

    def primary(self):
        kind, text = self.take()
        if kind == "num":
            return float(text) if "." in text else int(text)
        if kind == "str":
            return text[1:-1].replace("''", "'")
        if text == "(":
            value = self.or_()
            self.take(")")
            return value
        if kind == "id":
            low = text.lower()
            if low in ("true", "false"):
                return low == "true"
            if low == "null":
                return None
            if self.peek() == "(":
                self.take("(")
                args = []
                while self.peek() != ")":
                    args.append(self.or_())
                    if self.peek() == ",":
                        self.take()
                self.take(")")
                return self.call(low, args)
            return self.ctx.get(text)
        raise SyntaxError(f"unexpected {text!r}")

    def call(self, name: str, args: list) -> Any:
        if name == "always":
            return True
        if name in ("success", "failure", "cancelled"):
            return self.status[name]
        if name == "contains":
            hay, needle = args
            if isinstance(hay, list):
                return any(equal(x, needle) for x in hay)
            return as_string(needle).casefold() in as_string(hay).casefold()
        if name == "startswith":
            return as_string(args[0]).casefold().startswith(as_string(args[1]).casefold())
        if name == "endswith":
            return as_string(args[0]).casefold().endswith(as_string(args[1]).casefold())
        if name == "format":
            return re.sub(r"\{(\d+)\}", lambda m: as_string(args[1 + int(m.group(1))]), args[0])
        if name == "tojson":
            return json.dumps(args[0], indent=2)
        if name == "fromjson":
            return json.loads(args[0])
        raise NameError(f"unknown function {name}()")


def ancestors(graph: dict[str, list[str]], job: str) -> set[str]:
    seen, todo = set(), list(graph[job])
    while todo:
        j = todo.pop()
        if j not in seen:
            seen.add(j)
            todo.extend(graph[j])
    return seen


def plan(workflow: dict, context: dict, results: dict | None = None) -> dict:
    """Decide which jobs run. ``results`` gives a job's result and outputs if it runs (default: success, no outputs)."""
    results = results or {}
    jobs = workflow["jobs"]
    graph = {j: ([d["needs"]] if isinstance(d.get("needs"), str) else list(d.get("needs", []))) for j, d in jobs.items()}
    done: dict[str, dict] = {}
    while len(done) < len(jobs):
        for jid in sorted(jobs):
            if jid in done or not set(graph[jid]) <= set(done):
                continue
            up = [done[a]["result"] for a in ancestors(graph, jid)]
            status = {"success": all(r == "success" for r in up), "failure": "failure" in up, "cancelled": False}
            cond = str(jobs[jid].get("if", "success()")).strip()
            inner = cond[3:-2] if cond.startswith("${{") else cond
            if not any(re.search(rf"\b{s}\s*\(", inner) for s in STATUS):
                inner = f"success() && ({inner})"
            ctx = {**context, "needs": {n: {"result": done[n]["result"], "outputs": done[n]["outputs"]} for n in graph[jid]}}
            runs = truthy(Evaluator(ctx, status).evaluate(inner))
            given = results.get(jid, {})
            done[jid] = {"runs": runs, "if": inner,
                         "result": given.get("result", "success") if runs else "skipped",
                         "outputs": given.get("outputs", {}) if runs else {}}
    return done


def interpolate(text: Any, context: dict) -> str:
    """Replace every ${{ expression }} in ``text`` with its value as a string."""
    return re.sub(r"\$\{\{(.*?)\}\}", lambda m: as_string(Evaluator(context).evaluate(m.group(1))), as_string(text))


def concurrency(workflow: dict, context: dict) -> dict | None:
    """The run's concurrency group (names ignore case), cancel-in-progress and queue; None without a group."""
    conf = workflow.get("concurrency")
    if conf is None:
        return None
    conf = conf if isinstance(conf, dict) else {"group": conf}
    return {"group": interpolate(conf["group"], context).casefold(),
            "cancel": interpolate(conf.get("cancel-in-progress", False), context) == "true",
            "queue": conf.get("queue", "single")}


MAX_PENDING = {"single": 1, "max": 100}


def admit(workflow: dict, contexts: list[dict]) -> list[str]:
    """"finishes" or "cancelled" for each run, when all of them arrive while the first is still running.

    A group has one running run. By default (queue: single) it has at most one pending run, and a newer
    run cancels the pending one, also with cancel-in-progress: false. queue: max keeps up to 100 pending
    and cancels what arrives after that. cancel-in-progress: true cancels the running run as well.
    """
    outcome = ["finishes"] * len(contexts)
    active: dict[str, list[int]] = {}          # group -> [running, pending, pending, ...]
    for i, context in enumerate(contexts):
        conf = concurrency(workflow, context)
        if conf is None:
            continue
        group = active.setdefault(conf["group"], [])
        if conf["cancel"]:
            dropped, group[:] = group[:], []
        elif len(group) - 1 < MAX_PENDING[conf["queue"]]:
            dropped = []                       # it runs, or it takes a free pending place
        elif conf["queue"] == "single":
            dropped = [group.pop()]            # the newer run takes the pending place
        else:
            outcome[i] = "cancelled"           # the queue is full
            continue
        group.append(i)
        for j in dropped:
            outcome[j] = "cancelled"
    return outcome


def main() -> int:
    import yaml

    wf = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
    ctx = json.load(open(sys.argv[2], encoding="utf-8"))
    print(json.dumps({j: v["result"] for j, v in plan(wf, ctx, ctx.get("results")).items()}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
