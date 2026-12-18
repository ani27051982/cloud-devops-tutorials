"""Lesson 03 integration: apply three module instances, isolate a change to one, upgrade wiki from v1 to v2.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import tfkit

LESSON = Path(__file__).resolve().parents[2]

UPGRADE = '''# Written by the test: upgrade module.wiki to static-site v2.
# Author: Animesh Kumar Dubey
module "wiki" {
  source = "./modules/static-site/v2"
  pages = {
    faq  = { title = "FAQ", body = "Questions." }
    home = { title = "Home", body = "Wiki home." }
  }
}
'''


def test_apply_composes_modules_and_keeps_instances_independent(workdir):
    wd = workdir(LESSON)
    tf = tfkit.TF(wd)
    tf.init()
    tf.apply()
    out = tf.outputs()

    assert out["names"] == {"blog": "acme-dev-blog", "docs": "acme-dev-docs", "wiki": "acme-dev-wiki"}
    assert out["page_counts"] == {"blog": 2, "docs": 2, "wiki": 2}
    for site, sid in out["site_ids"].items():
        assert re.fullmatch(rf"acme-dev-{site}-[0-9a-f]{{4}}", sid)
    assert len(set(out["site_ids"].values())) == 3, "each instance has its own random_id"

    index = (wd / out["index_paths"]["blog"]).read_text()
    assert index == "<ul><li><a href='about.html'>About</a></li><li><a href='posts.html'>Posts</a></li></ul>"
    assert (wd / "out/acme-dev-wiki/home.html").read_text() == "<h1>home</h1><p>Wiki home.</p>"
    assert not (wd / "out/acme-dev-wiki/index.html").exists(), "v1 has no index"

    state = tf.state_list()
    assert 'module.blog.local_file.page["about"]' in state
    assert 'module.docs.local_file.page["install"]' in state
    assert "module.wiki.random_id.suffix" in state
    assert len(state) == 11

    # A different environment renames every site: random_id keepers force new ids, files move.
    plan = tf.plan_json("-var", "environment=staging")
    touched = tfkit.changed(plan)
    assert len(touched) == 11 and all(a == ["delete", "create"] for a in touched.values())


def test_upgrading_one_caller_from_v1_to_v2_needs_init_and_touches_only_that_module(workdir):
    wd = workdir(LESSON)
    tf = tfkit.TF(wd)
    tf.init()
    tf.apply()
    ids_before = tf.outputs()["site_ids"]

    (wd / "upgrade_override.tf").write_text(UPGRADE)
    code, text = tf.plan_exit()
    assert code == 1 and "terraform init" in text, "a changed module source must be installed first"

    tf.init()
    plan = tf.plan_json()
    assert tfkit.changed(plan) == {
        'module.wiki.local_file.page["faq"]': ["delete", "create"],
        'module.wiki.local_file.page["home"]': ["delete", "create"],
        "module.wiki.local_file.index": ["create"],
    }
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    out = tf.outputs()
    assert out["site_ids"] == ids_before, "same random_id address and keepers: the id survives the upgrade"
    assert (wd / "out/acme-dev-wiki/index.html").exists()
    assert (wd / "out/acme-dev-wiki/home.html").read_text() == "<h1>Home</h1><p>Wiki home.</p>"
