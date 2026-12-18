"""The orders function app's logic, kept free of bindings so it is plain Python to test.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

LESSON = Path(__file__).resolve().parents[1]


def indexed(app) -> dict:
    """The app's functions by name. ``get_functions()`` checks names are unique and may only
    run once per app object (the host calls it too), so tests share this one result."""
    if not hasattr(app, "_lesson_index"):
        app._lesson_index = {f.get_function_name(): f for f in app.get_functions()}
    return app._lesson_index
