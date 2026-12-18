"""A small evaluator for the subset of CEL that IAM conditions and WIF attribute conditions use.

Author: Animesh Kumar Dubey

Supported: string, int, bool and list literals; dotted names (request.time,
resource.name, assertion.repository); == != < <= > >=; && || !; `in`; parentheses;
the methods startsWith, endsWith, contains; and timestamp("RFC 3339"). That covers the
condition shapes Google documents for resource names, types, dates and token claims.
Anything else raises CelError, so an unsupported condition is never silently true.
"""

from __future__ import annotations

import operator
import re
from datetime import datetime
from typing import Any

TOKEN = re.compile(r"""\s*(?:(?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(?P<num>\d+)|(?P<op>&&|\|\||==|!=|<=|>=|[<>!().,\[\]])|(?P<name>[A-Za-z_][A-Za-z0-9_]*))""")


OPS = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
       ">": operator.gt, ">=": operator.ge}


class CelError(ValueError):
    pass


def tokens(src: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    src = src.rstrip()
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m or m.end() == pos:
            raise CelError(f"cannot read {src[pos:]!r}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        pos = m.end()
    return out


def timestamp(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class _Parser:
    def __init__(self, src: str, env: dict[str, Any]):
        self.t, self.i, self.env = tokens(src), 0, env

    def peek(self, value: str | None = None) -> bool:
        return self.i < len(self.t) and (value is None or self.t[self.i][1] == value)

    def take(self, value: str | None = None) -> tuple[str, str]:
        if not self.peek(value):
            raise CelError(f"expected {value or 'more input'} at token {self.i}")
        self.i += 1
        return self.t[self.i - 1]

    def parse(self) -> Any:
        v = self.or_()
        if self.i != len(self.t):
            raise CelError(f"unexpected {self.t[self.i][1]!r}")
        return v

    # no short-circuit on errors: both sides are always parsed, as a type check would
    def or_(self):
        v = self.and_()
        while self.peek("||"):
            self.take()
            r = self.and_()
            v = _bool(v) or _bool(r)
        return v

    def and_(self):
        v = self.cmp()
        while self.peek("&&"):
            self.take()
            r = self.cmp()
            v = _bool(v) and _bool(r)
        return v

    def cmp(self):
        v = self.unary()
        for op in ("==", "!=", "<=", ">=", "<", ">", "in"):
            if self.peek(op):
                self.take()
                r = self.unary()
                if op == "in":
                    return v in r
                if op in ("<", "<=", ">", ">=") and type(v) is not type(r):
                    raise CelError(f"cannot compare {type(v).__name__} with {type(r).__name__}")
                return OPS[op](v, r)
        return v

    def unary(self):
        if self.peek("!"):
            self.take()
            return not _bool(self.unary())
        return self.postfix()

    def postfix(self):
        v = self.primary()
        while self.peek("."):
            self.take()
            name = self.take()[1]
            if self.peek("("):
                args = self.args()
                v = _method(v, name, args)
            else:
                if not isinstance(v, dict) or name not in v:
                    raise CelError(f"no field {name}")
                v = v[name]
        return v

    def args(self):
        self.take("(")
        out = []
        while not self.peek(")"):
            out.append(self.or_())
            if self.peek(","):
                self.take()
        self.take(")")
        return out

    def primary(self):
        kind, text = self.take()
        if kind == "str":
            return bytes(text[1:-1], "utf-8").decode("unicode_escape")
        if kind == "num":
            return int(text)
        if text == "(":
            v = self.or_()
            self.take(")")
            return v
        if text == "[":
            items = []
            while not self.peek("]"):
                items.append(self.or_())
                if self.peek(","):
                    self.take()
            self.take("]")
            return items
        if kind == "name":
            if text in ("true", "false"):
                return text == "true"
            if text == "timestamp":
                (arg,) = self.args()
                return timestamp(arg)
            if text not in self.env:
                raise CelError(f"unknown name {text}")
            return self.env[text]
        raise CelError(f"unexpected {text!r}")


def _bool(v):
    if not isinstance(v, bool):
        raise CelError(f"expected a bool, got {v!r}")
    return v


def _method(v, name, args):
    if not isinstance(v, str) or name not in ("startsWith", "endsWith", "contains") or len(args) != 1:
        raise CelError(f"unsupported call {name}")
    return {"startsWith": v.startswith, "endsWith": v.endswith, "contains": v.__contains__}[name](args[0])


def evaluate(expression: str, env: dict[str, Any]) -> bool:
    """True or False for a condition; CelError when it cannot be evaluated."""
    return _bool(_Parser(expression, env).parse())
