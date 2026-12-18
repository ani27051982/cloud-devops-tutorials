# static-site module: changelog

Author: Animesh Kumar Dubey

Versioned by path: every major version is its own folder, and a caller pins one with
`source = "./modules/static-site/v2"`. Moving a caller to a new major is a reviewed change to
that caller's `source` (and a `terraform init`), never a surprise.

## v2 (breaking)

* `pages` is now `map(object({ title = string, body = string }))` (v1: `map(string)`).
* A generated `index.html` linking every page; the page key `index` is reserved.
* New output `index_path`. `site_id`, `page_paths` and `page_count` keep their v1 meaning.
* Upgrading a caller replaces its page files (their content now uses the title) and creates the
  index; `random_id.suffix` keeps its address and keepers, so `site_id` does not change.

## v1

* One file per page from `map(string)`, and `site_id` from a 2-byte `random_id`.
