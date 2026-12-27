# Actions anatomy: events, jobs, steps, contexts, expressions and outputs in one workflow

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-01-actions-anatomy.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> GitHub Actions (ubuntu-24.04 runners), actionlint v1.7.10, Python 3.13, bash. From this folder: `make test`; `make lint` runs actionlint and the repository rules, `make version` shows the version script for three events.

First lesson of the section; the next ones reuse this workflow's shape. Next: [02-matrix-and-caching](../02-matrix-and-caching/). Section index: [cicd/](../). CI for this section: [.github/workflows/cicd.yml](../../.github/workflows/cicd.yml). Related: [stateless services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (why every job starts on a fresh runner and must carry state through outputs).

![An event starts the run; meta, lint and test run in parallel; build runs only when meta's publish output is true; summary always runs and reads every job's result](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  E[push / pull_request / workflow_dispatch] --> M[meta<br/>version, publish]
  E --> L[lint]
  E --> T[test]
  M -->|needs.meta.outputs| B[build<br/>if publish == 'true']
  L --> B
  T --> B
  B --> S["summary<br/>if: always()"]
  M --> S
  L --> S
  T --> S
```

The example workflow is [workflows/ci.yml](workflows/ci.yml). It sits in this lesson's folder, not in `.github/workflows/`, so it never runs here; copy it to `.github/workflows/` in your own repository to use it.

## The problem

A workflow file looks like a script, but GitHub runs it as a graph. Each job gets a fresh VM, so a variable set in one job does not exist in the next; jobs without `needs` all start at once; a job whose dependency was skipped is skipped too, unless its `if:` says otherwise; and expressions follow their own rules (`'PUSH' == 'push'` is true, `inputs.publish || false` returns a value, not a boolean). Getting one of these wrong costs real money and time: a workflow that pushes an image from every pull request publishes untested code, and one that runs `build` before `test` has finished wastes a 10-minute runner on every push.

The default `GITHUB_TOKEN` in a repository created before February 2023 has write access to contents, packages and more. One injected `${{ github.event.pull_request.title }}` in a `run:` line turns that into a supply-chain incident.

## When to use it and when not to

Use one workflow per deliverable (here: the orders service) with small jobs that run in parallel and a single decision job (`meta`) whose outputs gate the expensive or dangerous job. Use `if: always()` only for reporting jobs.

**Do not** put long logic in `run:` blocks: put it in a script under version control (here `scripts/compute-version.sh`) that you can run and test on a laptop. Do not use `act` or similar emulators to test the workflow itself; test the scripts and lint the YAML, which is what this lesson does.

## Requirements

**Functional**

- Push to `main`, a `v*` tag, a pull request, or a manual run (with a `publish` input) start the workflow; for `main` and pull requests only changes under `apps/orders/` count (GitHub does not apply `paths` to tag pushes).
- `meta` computes `version` (`1.4.2`, `main-0123456`, `pr42-0123456`, `feature-x-0123456`) and `publish` (true for tags and `main`, false for pull requests, the input for manual runs); a tag that is not SemVer fails the run.
- `build` needs `meta`, `lint` and `test`, runs only when `publish == 'true'`, and exposes the pushed image as an output.
- `summary` always runs, writes a table of every job's result to the step summary, and fails if any job failed or was cancelled (a skipped `build` is fine).

**Non-functional**

- Top-level `permissions: contents: read`; only `build` adds `packages: write`.
- Every job has `timeout-minutes`; actions are pinned by major version.
- `concurrency` keeps one run per pull request and cancels its older runs; every push to `main`, every tag and every manual run finishes.
- No `${{ }}` with user-controlled text (`github.head_ref`, titles, bodies) inside `run:`; values reach scripts through `env:`.
- actionlint (with shellcheck) reports nothing.

## How it works

**Triggers and inputs.** `on:` lists the events; `paths:` filters them; `workflow_dispatch.inputs.publish` is a typed boolean that appears as a checkbox in the UI and as `inputs.publish` in expressions.

**Job outputs.** A step writes `key=value` lines to the file named by `$GITHUB_OUTPUT`; the job maps step outputs to job outputs; a later job reads them through `needs`:

```yaml
meta:
  outputs:
    version: ${{ steps.version.outputs.version }}
    publish: ${{ steps.version.outputs.publish }}
  steps:
    - id: version
      env:
        EVENT_NAME: ${{ github.event_name }}
        REF: ${{ github.ref }}
        FORCE_PUBLISH: ${{ inputs.publish || false }}
      run: cicd/01-actions-anatomy/scripts/compute-version.sh
build:
  needs: [meta, lint, test]
  if: needs.meta.outputs.publish == 'true'
```

Outputs are always strings, which is why the comparison is with `'true'`, not `true`. `inputs.publish || false` returns `false` on a push, where `inputs` is empty.

**Status functions.** An `if:` without a status function gets an implicit `success() &&` in front: `build` is skipped when `test` fails. `summary` uses `always()` so it runs anyway, and reads `toJSON(needs)` to see each result.

**Concurrency.** The group decides which runs know about each other:

```yaml
concurrency:
  group: orders-ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

A pull request has one group, so a second push cancels the first run. Every other run is alone in its group (`run_id` is unique), so each push to `main` is built and publishes its own `main-<sha>` image.

The shorter `group: orders-ci-${{ github.ref }}` with `cancel-in-progress: false` looks as if it does the same, and does not. By default a group has at most one running and one pending run, and a newer run cancels the pending one ([GitHub's documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)). `cancel-in-progress: false` protects only the run that has started: with three pushes to `main` during one build, the second is cancelled and its image is never published.

Runs with their own group overlap and can finish in any order. That is safe here because every image tag is unique to its commit. It is not safe for a deploy, or for a moving tag such as `latest`, where an older run could finish last and win. Give a deploy one fixed group without `cancel-in-progress`, as [08-oidc-to-cloud](../08-oidc-to-cloud/) does: one deploy runs at a time and a waiting one is replaced by the newest, which is what you want when only the latest state matters. When every deploy must run, in order, `queue: max` keeps up to 100 runs waiting; GitHub added it in [May 2026](https://github.blog/changelog/2026-05-07-github-actions-concurrency-groups-now-allow-larger-queues), it cannot be combined with `cancel-in-progress: true`, and the actionlint v1.7.10 this lesson uses still reports it as an unknown key.

**The planner.** `scripts/plan.py` is a small model of how GitHub decides which jobs run: it parses `if:` expressions with GitHub's rules (case-insensitive string comparison, numeric coercion of mixed types, `&&`/`||` returning operands, `contains`, `startsWith`, `format`, `toJSON`) and walks the `needs` graph. The tests use it to state, for each event, which jobs run. Its `admit()` applies the concurrency rule above to runs that arrive while an earlier one is running, and says which finish and which are cancelled; it is a model of the documented rule, not a run on GitHub.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make lint` | actionlint on `workflows/` in a throwaway repository layout, then the repository rules as notes |
| `make version` | `compute-version.sh` for a push to `main`, a tag and a pull request |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c01_anatomy.py` | actionlint is clean; least-privilege permissions, pinned actions, timeouts, concurrency; the rule checker catches a missing `permissions:` and concurrency, an unneeded `contents: write`, a missing timeout, `ubuntu-latest`, `actions/checkout@main` and a pull request title in `run:`; every `needs.X.outputs.Y` exists and the script writes it; `compute-version.sh` for six events and two bad tags; the summary table and exit code; ten expression rules; a failed `test` skips `build` but not `summary`; four pushes to `main` during one run all finish, a newer push cancels only its own pull request's run, and the model gives GitHub's documented result for a shared group, `cancel-in-progress: true` and `queue: max` |
| regression | `tests/regression/test_c01_graph.py` | the needs graph, waves, `if:` conditions, outputs and timeouts equal `golden/needs-graph.json`; the plan for a tag, `main`, a pull request and a manual run equals `golden/plans.json`; the concurrency group and the fate of three overlapping runs per event equal `golden/concurrency.json` |
| integration | `tests/integration/test_c01_meta_job.py` | the `meta` step's real `run:` line with the env the workflow would give it writes `$GITHUB_OUTPUT`, the job maps it, and the planner runs or skips `build` for four events |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| `if: needs.meta.outputs.publish == true` | `build` never runs: outputs are strings | compare with `'true'` (unit test on the `if:`) |
| Output name typo (`steps.versoin.outputs.version`) | empty version, image tagged `orders:` | the outputs test checks every reference resolves |
| `${{ github.event.pull_request.title }}` in `run:` | a crafted title runs commands with the job's token | pass through `env:` (unit test on untrusted text) |
| No `permissions:` | the token can push code and packages from every job | top-level `contents: read`, per-job additions |
| No `timeout-minutes` | a hung test holds a runner for 6 hours, the default | a timeout on every job |
| Summary job with `if: success()` | failures go unreported in the summary | `if: always()` and an exit code from the table |
| `cancel-in-progress: true` on `main` | a later push cancels the publish of an earlier one | cancel only for pull requests |
| One group per ref on `main`, `cancel-in-progress: false` | three quick pushes: the middle run is cancelled while pending, its version is missing from the registry | a group per run (`run_id`), or `queue: max` when runs must not overlap (unit test on four pushes) |

## Real-world notes

- Large repositories split this into a `meta` or `changes` job (often with path filters) that decides what to build, then fan out; outputs are the only way to pass the decision along.
- Organisations set the default token to read-only at the organisation level and review every `write` in code review; tools like actionlint, zizmor and OpenSSF Scorecard flag missing permissions and injection.
- Pinning actions to a full commit SHA is stricter than a major tag (the tag can be moved); this repository pins by major for readability and the rule checker accepts both.
- Step summaries (`$GITHUB_STEP_SUMMARY`) are where people look first; a table of job results with versions saves opening each log.
