# Reusable workflows and composite actions: one Go CI with a typed contract, and the checks that keep callers honest

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-03-reusable-workflows-and-composite-actions.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> GitHub Actions (`workflow_call`, composite actions), actions/setup-go@v5, actionlint v1.7.10, Go 1.27, Python 3.13. From this folder: `make test`; `make contract` checks the caller against the callee, `make coverage` runs the gate on the orders service.

Builds on [01-actions-anatomy](../01-actions-anatomy/) (job outputs) and [02-matrix-and-caching](../02-matrix-and-caching/) (the Go cache now lives in a composite action). Next: [04-service-containers](../04-service-containers/). Section index: [cicd/](../). Related: [API gateway](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/api-gateway) (one shared entry point with a published contract, the same idea for pipelines).

![caller.yml calls the reusable workflow with typed inputs and a named secret; the callee's test job uses the composite action, runs go test with a cover profile and the coverage gate, and returns coverage and go-version as outputs that the caller's report job reads; contract.py and actionlint each reject six bad callers](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  C[caller.yml<br/>job orders: uses] -->|with + secrets| R[reusable-go-ci.yml<br/>on: workflow_call]
  R --> T[job test]
  T -->|uses| A[actions/setup-go-cached<br/>composite]
  T --> G[coverage_gate.py]
  T -->|outputs.coverage| P[caller job report]
  K[contract.py + actionlint] -.check.-> C
```

Files: [workflows/reusable-go-ci.yml](workflows/reusable-go-ci.yml) (the callee), [workflows/caller.yml](workflows/caller.yml), [actions/setup-go-cached/action.yml](actions/setup-go-cached/action.yml). In a real repository they go in `.github/workflows/` and `.github/actions/`; the tests copy them there in a temporary folder (`cicdkit.sandbox`) so the `./.github/...` references resolve.

## The problem

Ten services with ten copies of the same 60-line CI file drift within months: one has the race detector, one pins an old Go, one forgot the timeout. Fixing a security problem (an injected `${{ }}` in `run:`) means ten pull requests.

Sharing the YAML moves the problem to the boundary. A caller that passes `threshold: 50` instead of `coverage-threshold: 50` finds out only when a run starts and fails on the invalid input; a renamed output (`coverage` to `percent`) breaks every caller's report job at once. The fix is to treat the callee's `workflow_call` block as an API: typed inputs, declared secrets, documented outputs, and a check on every caller.

## When to use it and when not to

**Reusable workflow** when whole jobs repeat (runner, permissions, several steps, a gate): callers get the jobs as a unit and cannot reorder them. **Composite action** when a few steps repeat inside different jobs (set up a toolchain, log in to a registry); it runs inside the caller's job with the caller's runner and token.

**Do not** make a reusable workflow for two lines of YAML, and do not nest them deeply (GitHub limits the nesting depth and the number of reusable workflows per run, and past two levels nobody can read the logs). Do not use `secrets: inherit` across repositories you do not control: the callee then receives every secret the caller has.

## Requirements

**Functional**

- The callee declares four typed inputs (`working-directory` required; `go-version`, `coverage-threshold`, `race` with defaults), one optional secret (`GOPRIVATE_TOKEN`) and two outputs (`coverage`, `go-version`) mapped from job outputs.
- The callee's job uses the composite action, runs `go test -coverprofile`, and fails below `coverage-threshold`; the coverage is an output even when the gate fails.
- The caller passes inputs and the secret by name; its report job reads `needs.orders.outputs.coverage`.
- `contract.py` names each of six broken callers (missing required input, unknown input, wrong type, unknown secret, unknown output, `steps` on a calling job) with one sentence, and actionlint rejects each of them too.

**Non-functional**

- Read-only token in both workflows; the calling job adds no permissions.
- The private-module token reaches the shell through `env:` only, and only when set.
- Composite `run:` steps declare `shell:` and take inputs through `env:`.

## How it works

**The contract** (`reusable-go-ci.yml`):

```yaml
on:
  workflow_call:
    inputs:
      working-directory: {type: string, required: true}
      coverage-threshold: {type: number, default: 60}
    secrets:
      GOPRIVATE_TOKEN: {required: false}
    outputs:
      coverage:
        value: ${{ jobs.test.outputs.coverage }}
```

Outputs go through three layers: step (`echo coverage=... >> $GITHUB_OUTPUT`), job (`outputs.coverage: ${{ steps.gate.outputs.coverage }}`), workflow (`value: ${{ jobs.test.outputs.coverage }}`). `test_the_contract` checks all three line up.

**The call** (`caller.yml`) is a job with `uses:` instead of `runs-on` and `steps`:

```yaml
orders:
  uses: ./.github/workflows/reusable-go-ci.yml
  with:
    working-directory: apps/orders/go
    coverage-threshold: 50
    race: ${{ github.event_name == 'push' }}
  secrets:
    GOPRIVATE_TOKEN: ${{ secrets.GOPRIVATE_TOKEN }}
```

**Secrets in `if:`.** The `secrets` context cannot be used in a step's `if:`, so the job exposes only a boolean: `HAS_PRIVATE_TOKEN: ${{ secrets.GOPRIVATE_TOKEN != '' }}`.

The step that uses the token comes before the composite action, because that action runs `go mod download`. In the other order a private module fails to download before the token is in place.

**The composite action** declares `runs.using: composite`; every `run:` step needs `shell:`, and its outputs map step outputs (`value: ${{ steps.version.outputs.go-version }}`).

**The checks.** `scripts/contract.py` reads the callee's `workflow_call` block and checks each calling job: required inputs present, no undeclared inputs or secrets, literal values of the declared type (expressions are left to run time), no `runs-on` or `steps`, and every `needs.<job>.outputs.<name>` declared. actionlint does the same for local files; the script also works when the callee is in another repository. `scripts/coverage_gate.py` totals a Go cover profile (a block listed twice counts once, covered if any listing has a hit), the way `go tool cover -func` does. It compares the exact value and rounds only the output: 59.96% becomes `coverage=60.0` but does not pass a threshold of 60.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make lint` | actionlint on callee, caller and composite action together; the repository rules |
| `make contract` | `contract.py caller.yml reusable-go-ci.yml` |
| `make coverage` | go test with a cover profile on the orders service, then the gate at 50% |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c03_contracts.py` | actionlint and the rules; the contract's inputs, types, secret and outputs, and that outputs map through job and step; the caller keeps the contract and passes secrets by name; each of six bad callers gets exactly its `# expect:` sentence from `contract.py` and its `# actionlint:` message from actionlint; `secrets: inherit`; expressions are not type-checked but literals are; the token step comes before `go mod download`; composite action rules, and actionlint reports a missing required action input; coverage totals and bad profiles; 59.96% fails a threshold of 60; the gate's output line and exit codes |
| regression | `tests/regression/test_c03_contract_golden.py` | the public contract of the reusable workflow and the composite action equals `golden/contract.json`, so any change to it is a visible diff |
| integration | `tests/integration/test_c03_coverage_gate.py` | on a real cover profile of the orders service, the gate passes at the caller's 50%, reports the same total as `go tool cover -func`, and fails at 99.9% while still writing the output |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Caller passes an undeclared input | `input "threshold" is not defined` (actionlint) or a run that fails at start | contract check in the caller's CI |
| Callee renames an output | every caller's report reads an empty string | golden file on the contract; version the callee (`@v1`, `@v2`) |
| `secrets: inherit` to another organisation's workflow | that workflow can read all your secrets | pass named secrets only |
| Callee asks for more permissions than the caller grants | `The nested job 'test' is requesting 'packages: write', but is only allowed 'packages: none'` | grant on the calling job, least privilege |
| Composite `run:` without `shell:` | the action fails to load | `shell: bash` on each run step |
| `${{ inputs.x }}` inside a composite `run:` | input text is executed as shell | pass through `env:` (`action_problems`) |
| Callee used from another repository while it says `uses: ./.github/actions/...` or runs a script by path | the action or file is not found: `./` is the caller's checkout | reference the action as `$/.github/actions/...` (GitHub resolves `$/` in the callee's repository, actionlint v1.7.10 does not know it yet; [workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)) and keep the script inside the action. This lesson's callee works for callers in the same repository only |
| Callee referenced by branch (`@main`) from another repository | an upstream push changes your pipeline | pin a tag or commit SHA |

## Real-world notes

- Platform teams keep reusable workflows in one repository (often `<org>/.github` or `<org>/workflows`), tag releases (`@v1`), and let services opt in; a changelog for the contract is as important as for a library.
- The `workflow_call` contract is the only typed interface between one workflow and another; teams that rely on it add a check like `contract.py` for callers in other repositories, which actionlint cannot see.
- Composite actions are cheaper to adopt (no new job, no extra runner startup) but their steps appear inside the caller's log; reusable workflows show up as separate jobs, which is clearer for long pipelines.
