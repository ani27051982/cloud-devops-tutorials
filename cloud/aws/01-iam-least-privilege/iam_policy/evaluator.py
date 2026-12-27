"""An IAM policy evaluator: the AWS decision logic for one account, small enough to read.

Author: Animesh Kumar Dubey

Order of evaluation (AWS "policy evaluation logic", single account):

1. an explicit ``Deny`` in any policy (guardrails/SCPs, resource, boundary, identity,
   session) wins;
2. every guardrail (SCP) must contain an ``Allow`` for the request;
3. a resource-based policy that names this principal allows it on its own;
4. otherwise an identity policy must allow it ...
5. ... and the permissions boundary, when there is one, must allow it too ...
6. ... and the session policy, when there is one.
Anything not allowed is an implicit deny.

Supported: Action/NotAction (case-insensitive wildcards), Resource/NotResource
(case-sensitive wildcards), Principal/NotPrincipal for resource policies, policy
variables (``${aws:username}``, ``${aws:PrincipalTag/team}``, ``${*}``), and the condition
operators AWS documents except ``BinaryEquals``, with ``...IfExists``, ``ForAnyValue:`` and
``ForAllValues:``. Principals are compared as whole ARNs: a statement that names an account,
or the role behind an assumed-role session, does not match here although it does in AWS.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

VERSION = "2012-10-17"


@dataclass(frozen=True)
class Request:
    """One API call as IAM sees it: who, what, on which resource, with which context keys."""

    action: str
    resource: str
    principal: str = "arn:aws:iam::123456789012:user/alice"
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    by: tuple[str, ...] = ()

    def __bool__(self) -> bool:  # ``if evaluate(...)`` reads naturally
        return self.allowed


@dataclass(frozen=True)
class Policy:
    name: str
    document: dict

    @property
    def statements(self) -> list[dict]:
        st = self.document.get("Statement", [])
        return [st] if isinstance(st, dict) else list(st)


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


# ---------------------------------------------------------------------------
# wildcards and policy variables
# ---------------------------------------------------------------------------
_VAR = re.compile(r"\$\{([^}]+)\}")
_SPECIAL = {"*": "*", "?": "?", "$": "$"}


class MissingVariable(Exception):
    """A ``${key}`` whose key is not in the request context: the element does not match."""


def substitute(text: str, request: Request, wildcard_safe: bool = True) -> str:
    """Replace ``${aws:username}`` etc. with request values; ``${*}`` is a literal ``*``.

    In patterns a substituted value is escaped so a username containing ``*`` cannot widen
    the match; the special variables produce a literal character.
    """

    def repl(m: re.Match) -> str:
        key = m.group(1)
        if key in _SPECIAL:
            return "\0" + _SPECIAL[key] if wildcard_safe else _SPECIAL[key]
        if "," in key:  # ${key, 'default'}
            key, default = (p.strip() for p in key.split(",", 1))
            value = _context_value(request, key)
            value = default.strip("'\"") if value is None else value
        else:
            value = _context_value(request, key)
        if value is None:
            raise MissingVariable(key)
        if isinstance(value, list):
            raise MissingVariable(f"{key} is multi-valued")
        value = str(value)
        return "".join("\0" + ch if ch in "*?" else ch for ch in value) if wildcard_safe else value

    return _VAR.sub(repl, text)


def _wildcard_regex(pattern: str, ignore_case: bool) -> re.Pattern:
    """``*`` and ``?`` are wildcards unless escaped by ``substitute`` (prefixed with NUL)."""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\0" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        out.append(".*" if ch == "*" else "." if ch == "?" else re.escape(ch))
        i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE | re.DOTALL if ignore_case else re.DOTALL)


def wildcard_match(pattern: str, value: str, ignore_case: bool = False) -> bool:
    return bool(_wildcard_regex(pattern, ignore_case).match(value))


# ---------------------------------------------------------------------------
# conditions
# ---------------------------------------------------------------------------
def _context_value(request: Request, key: str) -> Any:
    """Condition keys are case-insensitive, tag keys after the slash included; values are not."""
    if key in request.context:
        return request.context[key]
    low = key.lower()
    for k, v in request.context.items():
        if k.lower() == low:
            return v
    return None


def _to_number(v: Any) -> float:
    return float(v)


def _to_date(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    s = str(v)
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return datetime.fromtimestamp(float(s), tz=timezone.utc)
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _to_bool(v: Any) -> bool:
    return str(v).lower() == "true"


def _arn_like(pattern: str, value: str) -> bool:
    """ARNs compare per colon-separated part, each part with wildcards (the last part may hold colons)."""
    p_parts, v_parts = pattern.split(":", 5), value.split(":", 5)
    if len(p_parts) != 6 or len(v_parts) != 6:
        return False
    return all(wildcard_match(p, v) for p, v in zip(p_parts, v_parts))


def _ip_in(cidr: str, value: str) -> bool:
    try:
        return ipaddress.ip_address(str(value)) in ipaddress.ip_network(str(cidr), strict=False)
    except ValueError:
        return False


# operator -> (compare(policy_value, request_value) -> bool, negated)
_OPS = {
    "StringEquals": (lambda p, v: str(p) == str(v), False),
    "StringNotEquals": (lambda p, v: str(p) == str(v), True),
    "StringEqualsIgnoreCase": (lambda p, v: str(p).lower() == str(v).lower(), False),
    "StringNotEqualsIgnoreCase": (lambda p, v: str(p).lower() == str(v).lower(), True),
    "StringLike": (lambda p, v: wildcard_match(str(p), str(v)), False),
    "StringNotLike": (lambda p, v: wildcard_match(str(p), str(v)), True),
    "NumericEquals": (lambda p, v: _to_number(v) == _to_number(p), False),
    "NumericNotEquals": (lambda p, v: _to_number(v) == _to_number(p), True),
    "NumericLessThan": (lambda p, v: _to_number(v) < _to_number(p), False),
    "NumericLessThanEquals": (lambda p, v: _to_number(v) <= _to_number(p), False),
    "NumericGreaterThan": (lambda p, v: _to_number(v) > _to_number(p), False),
    "NumericGreaterThanEquals": (lambda p, v: _to_number(v) >= _to_number(p), False),
    "DateEquals": (lambda p, v: _to_date(v) == _to_date(p), False),
    "DateNotEquals": (lambda p, v: _to_date(v) == _to_date(p), True),
    "DateLessThan": (lambda p, v: _to_date(v) < _to_date(p), False),
    "DateLessThanEquals": (lambda p, v: _to_date(v) <= _to_date(p), False),
    "DateGreaterThan": (lambda p, v: _to_date(v) > _to_date(p), False),
    "DateGreaterThanEquals": (lambda p, v: _to_date(v) >= _to_date(p), False),
    "Bool": (lambda p, v: _to_bool(p) == _to_bool(v), False),
    "IpAddress": (lambda p, v: _ip_in(p, v), False),
    "NotIpAddress": (lambda p, v: _ip_in(p, v), True),
    "ArnEquals": (lambda p, v: _arn_like(p, v), False),
    "ArnLike": (lambda p, v: _arn_like(p, v), False),
    "ArnNotEquals": (lambda p, v: _arn_like(p, v), True),
    "ArnNotLike": (lambda p, v: _arn_like(p, v), True),
}


def _one_condition(op: str, key: str, policy_values: Any, request: Request) -> bool:
    qualifier, _, base = op.rpartition(":")
    if_exists = base.endswith("IfExists")
    base = base[: -len("IfExists")] if if_exists else base
    has_wildcards = base.endswith("Like") or base.startswith("Arn")  # ArnEquals matches like ArnLike
    values = [substitute(str(v), request, wildcard_safe=has_wildcards) for v in _as_list(policy_values)]
    actual = _context_value(request, key)

    if base == "Null":  # "true": key must be absent; "false": key must be present
        want_absent = _to_bool(values[0]) if values else True
        return (actual is None) == want_absent
    if base not in _OPS:
        raise ValueError(f"unknown condition operator {op}")
    compare, negated = _OPS[base]

    if actual is None or actual == []:
        if qualifier == "ForAllValues":
            return True  # the famous pitfall: no values means "all of them match"
        if if_exists:
            return True
        if qualifier == "ForAnyValue":
            return False  # no value, so none that satisfies the operator, negated or not
        return negated  # a negated operator on a missing key is true

    actual_values = _as_list(actual)

    def matches(v: Any) -> bool:
        hit = any(compare(p, v) for p in values)
        return not hit if negated else hit

    if qualifier == "ForAllValues":
        return all(matches(v) for v in actual_values)
    if negated and qualifier != "ForAnyValue":
        return all(matches(v) for v in actual_values)  # not equal to any listed value
    return any(matches(v) for v in actual_values)


def conditions_hold(block: dict | None, request: Request) -> bool:
    """Every operator and every key must hold (AND); values of one key are alternatives (OR)."""
    for op, keys in (block or {}).items():
        for key, values in keys.items():
            try:
                if not _one_condition(op, key, values, request):
                    return False
            except MissingVariable:
                return False
    return True


# ---------------------------------------------------------------------------
# statements and policies
# ---------------------------------------------------------------------------
def _match_actions(patterns: Iterable[str], action: str) -> bool:
    return any(wildcard_match(p, action, ignore_case=True) for p in patterns)


def _match_resources(patterns: Iterable[str], request: Request) -> bool:
    for p in patterns:
        try:
            if wildcard_match(substitute(p, request), request.resource):
                return True
        except MissingVariable:
            continue
    return False


def _match_principal(principal: Any, request: Request) -> bool:
    if principal == "*":
        return True
    for kind, values in (principal or {}).items():
        for v in _as_list(values):
            if v == "*" or v == request.principal:
                return True
    return False


def statement_applies(st: dict, request: Request, resource_policy: bool = False) -> bool:
    if "Action" in st and not _match_actions(_as_list(st["Action"]), request.action):
        return False
    if "NotAction" in st and _match_actions(_as_list(st["NotAction"]), request.action):
        return False
    if "Resource" in st and not _match_resources(_as_list(st["Resource"]), request):
        return False
    if "NotResource" in st and _match_resources(_as_list(st["NotResource"]), request):
        return False
    if resource_policy:
        if "Principal" in st and not _match_principal(st["Principal"], request):
            return False
        if "NotPrincipal" in st and _match_principal(st["NotPrincipal"], request):
            return False
    return conditions_hold(st.get("Condition"), request)


def _hits(policies: Iterable[Policy], request: Request, effect: str, resource_policy: bool = False) -> list[str]:
    out = []
    for pol in policies:
        for i, st in enumerate(pol.statements):
            if st.get("Effect") == effect and statement_applies(st, request, resource_policy):
                out.append(f"{pol.name}/{st.get('Sid', i)}")
    return out


def evaluate(request: Request, identity: Iterable[Policy] = (), *, boundary: Policy | None = None,
             guardrails: Iterable[Policy] = (), resource: Iterable[Policy] = (),
             session: Policy | None = None) -> Decision:
    identity, guardrails, resource = list(identity), list(guardrails), list(resource)
    everything = [*guardrails, *identity, *([boundary] if boundary else []), *([session] if session else [])]

    denies = _hits(everything, request, "Deny") + _hits(resource, request, "Deny", resource_policy=True)
    if denies:
        return Decision(False, "explicit deny", tuple(denies))
    for g in guardrails:
        if not _hits([g], request, "Allow"):
            return Decision(False, f"implicit deny: guardrail {g.name} does not allow it", (g.name,))

    res_allows = _hits(resource, request, "Allow", resource_policy=True)
    if res_allows:
        return Decision(True, "allowed by resource policy", tuple(res_allows))

    allows = _hits(identity, request, "Allow")
    if not allows:
        return Decision(False, "implicit deny: no identity policy allows it")
    if boundary and not _hits([boundary], request, "Allow"):
        return Decision(False, f"implicit deny: outside permissions boundary {boundary.name}", (boundary.name,))
    if session and not _hits([session], request, "Allow"):
        return Decision(False, f"implicit deny: outside session policy {session.name}", (session.name,))
    return Decision(True, "allowed by identity policy", tuple(allows))
