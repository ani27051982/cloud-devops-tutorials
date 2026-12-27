"""The diagram renderer: text wrapping, layout checks, the SVG and PNG writers and the command line.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image

import render_diagrams as rd

TOOL = Path(rd.__file__)


def spec(**over) -> dict:
    """Three columns: a tall and a short box on the left, one in the middle, two on the right."""
    base = {
        "title": "Orders <service> & friends",
        "subtitle": "how a request travels",
        "columns": [
            {"name": "Client", "color": "gray", "boxes": [
                {"id": "user", "title": "User", "lines": ["a browser", "or curl"]},
                {"id": "cli", "title": "CLI"},
            ]},
            {"name": "Cluster", "color": "blue", "boxes": [
                {"id": "svc", "title": "Service", "lines": ["ClusterIP"], "color": "green"},
            ]},
            {"name": "Data", "color": "amber", "boxes": [
                {"id": "db", "title": "Postgres", "lines": ["one replica"]},
                {"id": "backup", "title": "Backup"},
            ]},
        ],
        "arrows": [
            {"from": "user", "to": "cli", "label": "down"},      # same column, downwards
            {"from": "backup", "to": "db", "label": "restore"},  # same column, upwards
            {"from": "user", "to": "svc", "label": "GET"},       # next column, different heights
            {"from": "cli", "to": "backup"},                     # two columns right, no label
            {"from": "db", "to": "user", "label": "reply"},      # two columns left
        ],
        "notes": ["Every number is measured by a test.", "Drawn by tools/render_diagrams.py."],
        "key": {"green": "the service under test"},          # svc has a color that no column has
    }
    base.update(over)
    return base


def test_font_path_finds_dejavu_and_explains_when_missing(monkeypatch, tmp_path):
    assert rd._font_path(False).endswith("DejaVuSans.ttf")
    assert rd._font_path(True).endswith("DejaVuSans-Bold.ttf")
    monkeypatch.setattr(rd, "FONT_DIRS", [tmp_path])
    with pytest.raises(SystemExit, match="font DejaVuSans.ttf not found; install fonts-dejavu-core"):
        rd._font_path(False)


def test_fonts_are_cached_per_size_weight_and_scale():
    assert rd.font(13) is rd.font(13)
    assert rd.font(13, True) is not rd.font(13)
    assert rd.font(13, scale=2).size == 26


def test_text_width_grows_with_the_text_and_bold():
    assert 0 < rd.text_w("ab", 14) < rd.text_w("abcd", 14) < rd.text_w("abcd", 14, True)


def test_wrap_breaks_on_words_and_keeps_a_long_word_whole():
    lines = rd.wrap("one two three four five six", 13, rd.text_w("one two three", 13))
    assert lines == ["one two three", "four five six"]
    assert rd.wrap("supercalifragilistic word", 13, 10) == ["supercalifragilistic", "word"]
    assert rd.wrap("", 13, 100) == [""]
    assert rd.wrap(42, 13, 100) == ["42"]


def test_layout_of_a_good_spec_has_no_errors_and_routes_every_arrow():
    c, errors = rd.layout(spec(), "x.yaml")
    assert errors == []
    assert c.w == 3 * rd.COL_W + 2 * rd.GAP_X + 80
    paths = [op.args["pts"] for op in c.ops if op.kind == "path"]
    assert len(paths) == 6                                          # five arrows and the sample in the key
    down, up, right, far_right, far_left, _ = paths
    assert len(down) == 2 and down[0][0] == down[1][0] and down[0][1] < down[1][1]
    assert len(up) == 2 and up[0][1] > up[1][1]
    assert len(right) == 4 and right[1][0] == right[2][0]           # right-angle bend between the columns
    assert far_right[1][0] == far_right[0][0] + rd.GAP_X / 2      # bends in the first gap
    assert 0 < far_left[0][0] - far_left[1][0] < rd.GAP_X + 50      # also in the first gap, clear of the arrow before it
    texts = [op.args["s"] for op in c.ops if op.kind == "text"]
    assert texts[:2] == ["Orders <service> & friends", "how a request travels"]
    assert {"down", "restore", "GET", "reply"} <= set(texts)
    assert "- Every number is measured by a test." in texts
    labels = [op for op in c.ops if op.kind == "text" and op.args["bg"] == "white"]
    assert len(labels) == 4
    svc = next(op for op in c.ops if op.kind == "rect" and not op.args["dash"] and op.args["fill"] ==
               rd.PALETTE["green"][1])
    assert svc.args["stroke"] == rd.PALETTE["green"][0]


def test_boxes_level_with_each_other_get_a_straight_arrow():
    s = {"title": "t", "columns": [{"name": "a", "boxes": [{"id": "a", "title": "A"}]},
                                   {"name": "b", "boxes": [{"id": "b", "title": "B"}]}],
         "arrows": [{"from": "a", "to": "b"}]}
    c, errors = rd.layout(s, "flat.yaml")
    assert errors == []
    pts, _ = [op.args["pts"] for op in c.ops if op.kind == "path"]  # the arrow and the sample in the key
    assert len(pts) == 2 and pts[0][1] == pts[1][1]
    assert c.w == 900  # never narrower than 900


def test_the_key_names_every_column_and_every_extra_color():
    c, errors = rd.layout(spec(), "x.yaml")
    texts = [op.args["s"] for op in c.ops if op.kind == "text"]
    start = texts.index("Color key")
    assert texts[start + 1:start + 5] == ["Client", "Cluster", "Data", "the service under test"]
    _, errors = rd.layout(spec(key={}), "x.yaml")
    assert errors == ["x.yaml: box 'svc' is green, which the key does not explain"]


def test_a_long_key_wraps_to_the_next_row():
    names = ["a rather long meaning number %d" % i for i in range(8)]
    items = [("blue", n) for n in names]
    c = rd.Canvas(900, 400)
    assert rd.draw_key(c, 100, items, 900) == rd.draw_key(None, 100, items, 900)
    ys = {op.args["y"] for op in c.ops if op.kind == "text" and op.args["s"] in names}
    assert len(ys) > 1


def _crosses_a_box(c, ignore=()):
    boxes = [op.args for op in c.ops if op.kind == "rect" and not op.args["dash"] and op.args["x1"] - op.args["x0"] == rd.BOX_W]
    paths = [op.args["pts"] for op in c.ops if op.kind == "path"]
    return [s for pts in paths for s in rd._segments(pts) for b in boxes
            if rd._hits(s, (b["x0"], b["y0"], b["x1"], b["y1"]), -1)]


def test_arrows_go_around_the_boxes_between_their_ends():
    row = [{"name": n, "boxes": [{"id": n + str(i), "title": n, "lines": ["one", "two"]} for i in range(3)]} for n in "abc"]
    arrows = [{"from": "a0", "to": "c0", "label": "over"}, {"from": "c2", "to": "a2", "label": "under"},
              {"from": "a1", "to": "c1"}, {"from": "b0", "to": "b2", "label": "beside"}, {"from": "a0", "to": "b1"}]
    c, errors = rd.layout({"title": "t", "columns": row, "arrows": arrows}, "x.yaml")
    assert errors == []
    assert _crosses_a_box(c) == []


def test_layout_reports_every_problem():
    bad = spec(title="", columns=[
        {"name": "A", "color": "pink", "boxes": [{"id": "", "title": "no id"}, {"id": "x"},
                                                 {"id": "x", "title": "again"}]},
        {"name": "B", "boxes": [{"id": "y", "title": "Y"}]},
    ], arrows=[{"from": "x", "to": "nowhere"},
               {"from": "x", "to": "y", "label": "a label far too long to fit between two columns"},
               {"from": "y", "to": "x", "label": "short"}])
    _, errors = rd.layout(bad, "bad.yaml")
    assert errors == [
        "bad.yaml: missing title",
        "bad.yaml: a box in column 'A' has no id",
        "bad.yaml: box 'x' has no title",
        "bad.yaml: duplicate box id 'x'",
        "bad.yaml: unknown color 'pink'",
        "bad.yaml: arrow 'x' -> 'nowhere' names an unknown box",
        "bad.yaml: arrow label 'a label far too long to fit between two columns' is too long",
    ]


def test_a_spec_without_columns_stops_early():
    c, errors = rd.layout({}, "empty.yaml")
    assert errors == ["empty.yaml: missing title", "empty.yaml: no columns"]
    assert (c.w, c.h, c.ops) == (10, 10, [])


def test_svg_has_every_shape_escaped_text_and_dashed_zones(tmp_path):
    c, _ = rd.layout(spec(), "x.yaml")
    out = tmp_path / "d.svg"
    rd.render_svg(c, out)
    svg = out.read_text()
    assert svg.startswith(f'<svg xmlns="http://www.w3.org/2000/svg" width="{c.w}" height="{c.h}"')
    assert svg.endswith("</svg>\n")
    assert "Orders &lt;service&gt; &amp; friends" in svg
    assert svg.count('stroke-dasharray="6 5"') == 3 + 1  # the columns and the sample in the key
    assert svg.count("<polyline") == 6 and svg.count("<polygon") == 6
    assert svg.count('font-weight="bold"') >= 4
    assert svg.count('fill="white"/>') == 1 + 4  # the page and one background per arrow label


def test_png_is_written_at_the_canvas_size(tmp_path):
    c, _ = rd.layout(spec(), "x.yaml")
    c.path([(10, 10), (40, 10)], head=False)
    out = tmp_path / "d.png"
    rd.render_png(c, out)
    with Image.open(out) as img:
        assert img.size == (c.w, c.h) and img.mode == "RGB"
        assert img.getpixel((2, 2)) == (255, 255, 255)


def write_spec(root: Path, where: str, data: dict | str) -> Path:
    p = root / where / "docs" / "architecture.yaml"
    p.parent.mkdir(parents=True)
    p.write_text(data if isinstance(data, str) else yaml.safe_dump(data))
    return p


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "ROOT", tmp_path)
    write_spec(tmp_path, "sec/01-good", spec())
    write_spec(tmp_path, "sec/02-other", spec(title="Other"))
    write_spec(tmp_path, ".git/ignored", "title: [")
    write_spec(tmp_path, "node_modules/pkg", "title: [")
    return tmp_path


def test_find_specs_skips_vendored_folders_and_narrows_with_only(repo):
    assert [p.relative_to(repo).as_posix() for p in rd.find_specs(None)] == [
        "sec/01-good/docs/architecture.yaml", "sec/02-other/docs/architecture.yaml"]
    assert [p.parent.parent.name for p in rd.find_specs("sec/02-other")] == ["02-other"]
    assert rd.find_specs("nowhere") == []


def test_main_renders_svg_and_png_next_to_each_spec(repo, capsys):
    assert rd.main([]) == 0
    assert capsys.readouterr().out == "2 diagram(s), 0 problem(s)\n"
    for lesson in ("01-good", "02-other"):
        docs = repo / "sec" / lesson / "docs"
        assert (docs / "architecture.svg").read_text().startswith("<svg")
        assert (docs / "architecture.png").stat().st_size > 1000


def test_main_check_writes_nothing(repo, capsys):
    assert rd.main(["--check", "--only", "sec/01-good"]) == 0
    assert capsys.readouterr().out == "1 diagram(s), 0 problem(s)\n"
    assert not list(repo.rglob("*.svg")) and not list(repo.rglob("*.png"))


def test_main_fails_on_a_bad_spec_and_skips_writing_it(repo, capsys):
    write_spec(repo, "sec/03-bad", {"title": "Bad", "columns": [{"name": "A", "boxes": [{"id": "a"}]}]})
    write_spec(repo, "sec/04-empty", "")
    assert rd.main([]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == ["ERROR sec/03-bad/docs/architecture.yaml: box 'a' has no title",
                   "ERROR sec/04-empty/docs/architecture.yaml: missing title",
                   "ERROR sec/04-empty/docs/architecture.yaml: no columns",
                   "4 diagram(s), 3 problem(s)"]
    assert not (repo / "sec/03-bad/docs/architecture.svg").exists()
    assert (repo / "sec/01-good/docs/architecture.svg").exists()


def test_every_diagram_in_the_repository_is_valid(monkeypatch, capsys):
    # the script run as a program, exactly as CI and the Makefile call it
    monkeypatch.setattr(sys, "argv", [str(TOOL), "--check"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(TOOL), run_name="__main__")
    out = capsys.readouterr().out
    assert e.value.code == 0, out
    assert out.endswith(" 0 problem(s)\n") and "ERROR" not in out
