# Helm: charts for the orders service, from anatomy to tested, migrated, composed releases

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/helm.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/helm--helm-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml)

Author: Animesh Kumar Dubey

> Helm v4.3.2, kubeconform v0.7.0, kind v0.33.0, PostgreSQL 17.12, helm-unittest 1.3.0, chart-testing v3.13.0. Every chart deploys the shared `orders:dev` image ([apps/orders](../apps/orders/contract.md)). Run one lesson with `make test` inside its folder, or the whole section from the repository root with `make test SECTION=helm`. CI: [.github/workflows/helm.yml](../.github/workflows/helm.yml).

| # | Lesson | What it proves |
|---|---|---|
| 01 | [chart-anatomy](01-chart-anatomy/) | A v2 chart lints strictly, renders to stable goldens, and on kind an install, upgrade, failed upgrade (old pods keep serving) and `rollback 2` leave the history install, upgrade, failed, `Rollback to 2` |
| 02 | [templates-and-helpers](02-templates-and-helpers/) | Named templates, `required`, `tpl`, sorted `range`, `with`, and a `checksum/config` annotation: scaling keeps the pods, a config change replaces all of them |
| 03 | [values-schema](03-values-schema/) | `values.schema.json` (draft 2020-12) rejects 9 kinds of bad values with exact messages in lint, template, install and upgrade; nothing reaches the cluster |
| 04 | [hooks-and-migrations](04-hooks-and-migrations/) | A pre-install/pre-upgrade Job migrates PostgreSQL 17 once per file, all-or-nothing, and every new pod is created after the Job's completion time |
| 05 | [dependencies-and-library-charts](05-dependencies-and-library-charts/) | A library chart shared by two app charts, an umbrella with `file://` dependencies built leaves first, and conditions that beat tags |
| 06 | [chart-testing](06-chart-testing/) | 15 helm-unittest tests catch a broken probe, `ct lint` passes, and a `helm test` hook succeeds on a good release and fails visibly on a wrong expectation |

## Test levels

| Level | Needs | Runs in CI job |
|---|---|---|
| unit | helm, kubeconform, Docker for helm-unittest and ct | `checks` |
| regression | helm | `checks` |
| integration | Docker (04's migration script), a kind cluster with `orders:dev` loaded (all lessons) | `integration` |

Shared helpers for this section are in [_lib/helmkit.py](_lib/helmkit.py) (render, lint, kubeconform, history, dependency builds in a temporary copy).
