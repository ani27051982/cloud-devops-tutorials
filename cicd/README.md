# CI/CD with GitHub Actions: workflows that are linted, least-privilege and tested, from anatomy to GitOps and OIDC

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> actionlint 1.7.10, shellcheck, Python 3.13, Go 1.27, Docker, kind v0.33.0, kustomize v5.8.3, kubeconform v0.7.0, Trivy 0.77.0, Syft v1.58.0, Argo Rollouts v1.10.2, Argo CD v3.6.7. Every lesson that runs code uses the shared orders service ([apps/orders](../apps/orders/contract.md)) or its `orders:dev` image. Run one lesson with `make test` inside its folder, or the whole section from the repository root with `make test SECTION=cicd`. CI: [.github/workflows/cicd.yml](../.github/workflows/cicd.yml).

Each lesson keeps its example workflows in `<lesson>/workflows/` (and composite actions in `<lesson>/actions/`), so they never run on this repository. The tests lint them with actionlint in a throwaway repository layout and check the rules every workflow here follows: read-only default permissions, write permissions only on the job that needs them, actions pinned to a major version, images pinned by tag, a concurrency group, a timeout on every job, and no untrusted event text inside `run:`. Nothing uses `act`: the scripts the workflows call are tested directly.

| # | Lesson | What it proves |
|---|---|---|
| 01 | [actions-anatomy](01-actions-anatomy/) | Events, jobs, `needs`, outputs and expressions in one workflow; the rule checker catches seven common mistakes; the version script and the job planner give the right answer for tags, `main`, pull requests and manual runs |
| 02 | [matrix-and-caching](02-matrix-and-caching/) | A Python matrix expander reproduces GitHub's `include`/`exclude` rules (golden of six jobs); the Go cache key changes with `go.sum` and a restored `GOCACHE` reports `(cached)` |
| 03 | [reusable-workflows-and-composite-actions](03-reusable-workflows-and-composite-actions/) | A typed `workflow_call` contract (golden), six bad callers each rejected with a named message, and a coverage gate run on the orders service's real profile |
| 04 | [service-containers](04-service-containers/) | A PostgreSQL 17.12 service, reproduced with `docker run`; the orders service keeps an order across a restart through `DATABASE_URL`, from the runner and from a container job |
| 05 | [build-scan-push](05-build-scan-push/) | buildx build, a Trivy gate on fixable CRITICAL findings proven on fixture reports, a Syft SBOM, and a push of the scanned bytes to a local `registry:3` |
| 06 | [progressive-delivery](06-progressive-delivery/) | Rolling, canary and blue/green updates on kind with Argo Rollouts: a canary pauses at 20%, is promoted, and ends Healthy on the new version |
| 07 | [gitops-argocd](07-gitops-argocd/) | Argo CD core syncs from a Git server in the cluster, undoes a manual change, applies a new commit and prunes a deleted object |
| 08 | [oidc-to-cloud](08-oidc-to-cloud/) | Deploy workflows for AWS, Azure and GCP with `id-token: write` on one job and no secrets; a checker shows each trust setting admits only the production deploy token and names 14 common mistakes |

## Test levels

| Level | Needs | Runs in CI job |
|---|---|---|
| unit | actionlint and shellcheck; kustomize and kubeconform for 06 and 07 (they fetch the pinned Argo manifests and CRD schemas) | `checks` |
| regression | Python; kustomize for 07 | `checks` |
| integration | Bash (01), Go (02, 03), Docker (04, 05: PostgreSQL, registry, Trivy, Syft) | `integration-docker` |
| integration | a kind cluster with `orders:dev` loaded (06, 07) | `integration-kind` |

08 has no integration level: it never calls a cloud. Shared helpers for this section are in [_lib/cicdkit.py](_lib/cicdkit.py) (load and lint workflows in a repository layout, the rule checker, kubeconform, kustomize, waiting).
