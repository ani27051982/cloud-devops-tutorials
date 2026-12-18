"""Regression: the function.json the host builds for each function (its bindings).

Author: Animesh Kumar Dubey
"""

import json

from testkit import golden

import function_app
from orders_fn import indexed


def test_function_json():
    golden(__file__, "function-json.json",
           {n: json.loads(f.get_function_json()) for n, f in indexed(function_app.app).items()})
