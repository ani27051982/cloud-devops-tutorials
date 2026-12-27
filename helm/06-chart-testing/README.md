# Chart testing: helm-unittest suites, a `helm test` hook, and chart-testing (ct lint)

Author: Animesh Kumar Dubey

> Helm v4.3.2, helm-unittest 1.3.0 (image `helmunittest/helm-unittest:4.3.2-1.3.0`), chart-testing v3.13.0 (image `quay.io/helmpack/chart-testing:v3.13.0`), kind v0.33.0. From this folder: `make test`; `make unittest` and `make ct-lint` run the tools alone.

Builds on [01-chart-anatomy](../01-chart-anatomy/) (the same chart plus tests) and [03-values-schema](../03-values-schema/) (validation is the first test). Section index: [helm/](../). CI for this chart: [.github/workflows/helm.yml](../../.github/workflows/helm.yml).

![helm-unittest (4 suites, 15 tests) and ct lint check the chart without a cluster; on kind, helm install then helm test runs the test hook pod, which passes for the installed greeting and fails, keeping the pod, for a wrong one](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph no cluster
    U[helm-unittest<br/>tests/*_test.yaml] --> C
    L[ct lint<br/>yamale + yamllint + helm lint per ci/*-values.yaml] --> C
  end
  C[charts/orders] --> I[helm install --wait]
  I --> T[helm test --logs]
  H[templates/tests/test-connection.yaml<br/>hook: test] -.runs as.-> T
```

## The problem

`helm lint` checks that a chart is well formed, not that it does what you meant. A refactor that changes `/healthz/ready` to `/ready` lints cleanly, renders cleanly, passes kubeconform, installs, and then every pod fails readiness. Goldens ([01](../01-chart-anatomy/)) catch it as a diff, but a 95-line diff is easy to approve. A unit test that says "the readiness probe is `/healthz/ready`" fails with that sentence; in this lesson `test_helm_unittest_catches_a_broken_probe` makes exactly that change to a copy and sees the deployment suite fail.

Inside the cluster, "pods are Ready" is still not "the service works": a Service with the wrong selector, a NetworkPolicy, or a missing ConfigMap key all leave pods Ready and users broken. A `helm test` hook calls the release the way a client does.

## When to use it and when not to

**helm-unittest** for every chart with logic (conditionals, helpers, defaults): it runs in milliseconds (15 tests in about 40 ms) and needs no cluster. **ct lint** in CI for every chart repository: it adds Chart.yaml schema checks, yamllint and one `helm lint` per `ci/*-values.yaml`. **helm test** for smoke checks after install or upgrade, run by your pipeline (Argo CD ignores `helm.sh/hook: test`; there the same pod is a `PostSync` hook).

**Do not** turn `helm test` into an end-to-end suite: it runs inside the release's namespace, with the release's permissions, and a slow or flaky test blocks every deploy. Do not unit-test what kubeconform already checks (field types); test your decisions.

## Requirements

**Functional**

- Four helm-unittest suites (deployment, service, test hook, NOTES; 15 tests) pass, and every non-helper template has a suite.
- Breaking the readiness path makes the suite fail.
- The test hook pod (`helm.sh/hook: test`, `restartPolicy: Never`, non-root, pinned `curlimages/curl:8.24.0`) checks readiness, the greeting the release was installed with (or `tests.expectedGreeting`), and creates an order.
- `helm template --skip-tests` leaves the hook out.
- `ct lint` passes with this lesson's `ct.yaml`, `ct/lintconf.yaml` and `ct/chart_schema.yaml`.

**Non-functional**

- Tools run from pinned images, the same on a laptop and in CI; helm-unittest runs on a copy because it writes `tests/__snapshot__`.
- The failed test pod is kept (`before-hook-creation`) so its logs can be read after a failed run.

## How it works

**helm-unittest** (`charts/orders/tests/deployment_test.yaml`):

```yaml
suite: deployment
templates:
  - templates/deployment.yaml
tests:
  - it: takes replicas and greeting from values
    set:
      replicaCount: 5
      greeting: bonjour
    asserts:
      - equal:
          path: spec.replicas
          value: 5
      - contains:
          path: spec.template.spec.containers[0].env
          content:
            name: GREETING
            value: bonjour
```

Each test sets values, renders the listed templates in memory and asserts on paths (`equal`, `contains`, `isNull`, `notExists`, `matchRegex`, `matchRegexRaw` for NOTES.txt). On Helm 4, plugins installed from a tarball must be signed unless you pass `--verify=false`; running the plugin's own image (`helmunittest/helm-unittest:<helm>-<plugin>`) avoids installing anything and pins both versions in one tag.

**The test hook** (`templates/tests/test-connection.yaml`) is a pod annotated `helm.sh/hook: test`. `helm install` does not create it; `helm test orders` does, waits for it, and reports `Succeeded` or `Failed`:

```sh
curl -fsS --connect-timeout 2 --retry 5 --retry-all-errors --retry-delay 2 http://orders:80/healthz/ready
version=$(curl -fsS http://orders:80/version)
echo "$version" | grep -q '"greeting":"bonjour"' || { echo 'expected greeting bonjour'; exit 1; }
```

**ct lint** (`ct.yaml`) checks each chart in `charts:` with the yamale schema `ct/chart_schema.yaml` (description and maintainers required), runs yamllint with `ct/lintconf.yaml` on `Chart.yaml`, `values.yaml` and `ci/*-values.yaml`, and runs `helm lint` once per `ci/*-values.yaml`. Maintainer validation (it calls the GitHub API) and the version-increment check (it compares with `main`) are off for this lesson. ct calls git inside its container; `GIT_CONFIG_*` environment variables mark the mounted checkout as a safe directory.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make unittest` | helm-unittest from its image on a temporary copy |
| `make ct-lint` | ct lint from its image, run at the repository root |
| `make install`, `make helm-test`, `make uninstall` | release `orders` in `h06-demo`, then `helm test --logs` |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h06_chart_tests.py` | 4 suites and 15 tests pass; a broken probe path fails the deployment suite; every template has a suite; hook pod shape; `--skip-tests`; lint and kubeconform for default and `ci/prod-values.yaml`; `ct.yaml` paths exist; `ct lint` passes (skipped on a laptop that cannot pull from quay.io, required in CI); inline comments meet the yamllint rule |
| regression | `tests/regression/test_h06_golden.py` | the render with the hook equals `golden/orders.yaml`; the list of suites and test names equals `golden/unittest-inventory.json` |
| integration | `tests/integration/test_h06_helm_test.py` | on kind: `helm test --logs` succeeds and prints `helm test passed` and the greeting; with `tests.expectedGreeting=hola` it fails, prints `expected greeting hola`, and the pod stays in `Failed` |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Template refactor changes behaviour | lint passes, pods never Ready | assert the decision in a unit test (this lesson's probe test) |
| Test pod deleted on success and failure | nothing to read after a failed `helm test` | `before-hook-creation`, and `helm test --logs` |
| `helm test` without a timeout | a hanging curl blocks the pipeline for 5 minutes | `curl --connect-timeout` and `--retry`, `helm test --timeout 3m` |
| `helm test` in the same second as the install | the pod runs before its node routes the new Service (up to about 0.6 s here): connection refused, or the request leaves the cluster | `--retry-all-errors` on the first call (`--retry` alone gives up on most errors) |
| helm-unittest run on the repository folder | `__snapshot__` folders appear in the working tree, or `read-only file system` | run on a copy (this lesson) |
| ct maintainer check | `Error validating maintainer ... 404` on private repos or non-GitHub names | `validate-maintainers: false` |
| ct in a container on a CI checkout | `detected dubious ownership in repository` | `safe.directory` via `GIT_CONFIG_*` |
| Tests silently deleted | coverage drops without anyone noticing | the inventory golden and the every-template-has-a-suite test |

## Real-world notes

- Public chart repositories (Bitnami, prometheus-community) run `ct lint` and `ct install` on every pull request; `ct install` creates a throwaway namespace per chart and runs `helm test`, which is what the integration test here does by hand.
- Teams put a `ci/*-values.yaml` per supported configuration (ingress on, HA, external database), so every lint run covers all of them.
- Snapshot tests (`matchSnapshot`) are popular but behave like goldens: they catch change, not intent. Assertions on the fields you care about read better in review.
