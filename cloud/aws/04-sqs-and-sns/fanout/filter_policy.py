"""SNS subscription filter policies, evaluated locally: what reaches each queue, and why.

Author: Animesh Kumar Dubey

A policy is ``{attribute: [conditions...]}``. Keys are ANDed, the conditions of one key
are ORed. A condition is a value (exact match; strings and numbers), or one of
``{"prefix": s}``, ``{"suffix": s}``, ``{"equals-ignore-case": s}``,
``{"anything-but": value | [values] | {"prefix": s}}``,
``{"numeric": [op, n, (op, n)]}``, ``{"exists": bool}``.
A missing attribute fails every condition except ``{"exists": false}`` (and
``anything-but``, which SNS also fails when the attribute is absent).

SNS limits a policy to 5 keys and 150 combinations (the product of the value counts);
``combinations()`` computes it so a test can keep the policy inside the limit.
"""

from __future__ import annotations

import math
from typing import Any

_NUM = {"=": lambda a, b: a == b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}


def _cond(cond: Any, present: bool, value: Any) -> bool:
    if isinstance(cond, dict):
        (op, arg), = cond.items()
        if op == "exists":
            return present is bool(arg)
        if not present:
            return False
        if op == "prefix":
            return isinstance(value, str) and value.startswith(arg)
        if op == "suffix":
            return isinstance(value, str) and value.endswith(arg)
        if op == "equals-ignore-case":
            return isinstance(value, str) and value.lower() == str(arg).lower()
        if op == "anything-but":
            if isinstance(arg, dict):
                return not _cond(arg, present, value)
            return value not in (arg if isinstance(arg, list) else [arg])
        if op == "numeric":
            try:
                num = float(value)
            except (TypeError, ValueError):
                return False
            pairs = list(zip(arg[0::2], arg[1::2]))
            return all(_NUM[o](num, float(n)) for o, n in pairs)
        raise ValueError(f"unknown filter operator {op}")
    if not present:
        return False
    if isinstance(cond, (int, float)) and not isinstance(cond, bool):
        try:
            return float(value) == float(cond)
        except (TypeError, ValueError):
            return False
    return value == cond


def matches(policy: dict | None, attributes: dict[str, Any]) -> bool:
    if not policy:
        return True
    for key, conditions in policy.items():
        present = key in attributes
        if not any(_cond(c, present, attributes.get(key)) for c in conditions):
            return False
    return True


def combinations(policy: dict) -> int:
    return math.prod(len(v) for v in policy.values())
