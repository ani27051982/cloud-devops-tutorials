"""Unit: the role assignment checker, rule by rule.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from msi_lesson import load
from msi_lesson.roles import BUILTIN, check, covers, scope_level, short

GOOD = load("orders-api")
RD = "/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Authorization/roleDefinitions/"


def test_the_lesson_assignments_have_no_problems():
    assert check(GOOD) == []


def test_role_ids_are_guids_and_names_unique():
    assert all(len(k) == 36 and k.count("-") == 4 for k in BUILTIN)
    assert len({v[0] for v in BUILTIN.values()}) == len(BUILTIN)


def test_scope_helpers():
    sa = GOOD["needs"][0]["resource"]
    assert scope_level("/subscriptions/x") == "subscription"
    assert scope_level("/subscriptions/x/resourceGroups/rg") == "resource group"
    assert scope_level(sa) == "resource"
    assert scope_level("/providers/Microsoft.Management/managementGroups/mg-shop") == "management group"
    assert covers("/subscriptions/x/resourceGroups/RG", "/subscriptions/x/resourceGroups/rg/providers/a/b/c")
    assert not covers("/subscriptions/x/resourceGroups/rg", "/subscriptions/x/resourceGroups/rg2/providers/a/b/c")
    assert short(sa) == "stordersexports/exports"


def mutate(i, **changes):
    doc = copy.deepcopy(GOOD)
    doc["assignments"][i].update(changes)
    return [p.split(" ")[0] for p in check(doc)]


@pytest.mark.parametrize("i,changes,rule", [
    (1, {"roleDefinitionId": RD + "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"}, "RA001"),  # receiver cannot send
    (0, {"roleDefinitionId": RD + "acdd72a7-3385-48ef-bd42-f606fba81ae7"}, "RA001"),  # Reader reads no blobs
    (0, {"roleDefinitionId": RD + "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"}, "RA002"),
    (2, {"scope": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-orders"}, "RA003"),
    (0, {"condition": None}, "RA004"),  # without the condition, Contributor also grants delete
    (0, {"conditionVersion": "1.0"}, "RA005"),
    (1, {"principalType": None}, "RA006"),
    (1, {"roleDefinitionId": RD + "12345678-0000-0000-0000-000000000000"}, "RA007"),
])
def test_each_rule(i, changes, rule):
    assert rule in mutate(i, **changes)


def test_duplicates_are_flagged():
    doc = copy.deepcopy(GOOD)
    doc["assignments"].append(copy.deepcopy(doc["assignments"][1]))
    assert [p[:5] for p in check(doc)] == ["RA008"]


def test_a_broader_scope_still_satisfies_the_need_but_is_flagged():
    doc = copy.deepcopy(GOOD)
    doc["assignments"][2]["scope"] = doc["assignments"][2]["scope"].rsplit("/secrets/", 1)[0].rsplit("/providers/", 1)[0]
    problems = check(doc)
    assert not any(p.startswith("RA001") for p in problems) and any(p.startswith("RA003") for p in problems)
