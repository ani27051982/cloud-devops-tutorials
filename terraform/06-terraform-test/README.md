# terraform test: mock providers for every rule, one real apply to keep the mocks honest

Author: Animesh Kumar Dubey

> Terraform 1.17.3 (`mock_provider` needs 1.7+), hashicorp/aws 6.8.0 against Moto 5.2.7 for the real
> apply; the mocked runs only need the provider's schema and use the newest 6.x, because `init` in the
> module follows its range `>= 6.0, < 7.0`. Run `make test` from inside this folder, or `make tf-test`
> for the Terraform suite alone.

Builds on [03-modules](../03-modules/) (a module with an interface) and
[05-environments](../05-environments/) (rules that differ in prod). Next:
[07-policy-and-linting](../07-policy-and-linting/) (rules about any configuration, not one module).

![Three .tftest.hcl files run against modules/artifact-bucket with mock_provider aws (no endpoint); the same module is applied for real through examples/moto against Moto](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph T[modules/artifact-bucket/tests]
    U[unit.tftest.hcl<br/>4 runs]
    V[validation.tftest.hcl<br/>5 runs]
    O[overrides.tftest.hcl<br/>1 run]
  end
  T -->|terraform test| M[artifact-bucket module]
  M -->|plan / apply| MP[mock_provider aws<br/>no endpoint]
  M -->|same source| EX[examples/moto] --> MOTO[(Moto)]
```

## The problem

A module's rules ("prod keeps object versions", "every bucket has an owner tag", "names are valid S3
names") are only true if something checks them on every change. Without tests the check is a
reviewer reading HCL. Testing against a real cloud account costs minutes per run, needs credentials in
CI and leaves resources behind when a run dies.

`terraform test` (GA in 1.6) runs `plan` or `apply` against a configuration and evaluates `assert`
blocks; `expect_failures` turns "this input must be rejected" into a passing test. Since 1.7,
`mock_provider` replaces a provider with one that knows its schema but makes no calls: computed values
are generated, or taken from `defaults`. In this lesson 10 runs finish in seconds with no AWS
credentials and no endpoint at all. The risk is that mocks agree with your assumptions instead of with
AWS; the lesson therefore applies the same module once against Moto and checks that the real ARN and
account id equal the mocked ones.

## When to use it and when not to

| Test | Use for | Not for |
|---|---|---|
| `command = plan` + `assert` | values the configuration computes: names, tags, counts, conditionals | computed attributes (unknown at plan time) |
| `expect_failures` | every `validation`, `precondition`, `postcondition` and `check` | a run that should succeed |
| `mock_provider` + `command = apply` | outputs that depend on computed values, without a cloud | behaviour of the provider or the API (eventual consistency, IAM) |
| `override_data` / `override_resource` | one run that needs a specific account, ARN or ID | replacing the whole provider (use `mock_provider`) |
| A real apply (emulator or sandbox account) | proving the mocks and the API agree | every pull request at scale (slow, costs money) |

## Requirements

**Functional (checked by the tests)**

* Bucket name is `<name>-<environment>`; caller tags are merged with `environment` and `managed-by`.
* Versioning defaults to `Enabled`; dev may suspend it; prod may not (precondition on `aws_s3_bucket.this`).
* Public access fully blocked; AES256 encryption.
* Invalid name, unknown environment and tags without `owner` are rejected.
* Mocked apply: `bucket_arn` and `account_id` are the mocked values; overrides replace them for one run.
* Real apply against Moto: `arn:aws:s3:::orders-artifacts-dev`, `Enabled`, account `123456789012`, the
  same values the mocks use; prod without versioning fails with the precondition message.
* Breaking the module (`AES256` -> `aws:kms`) makes the suite fail: `9 passed, 1 failed`.

**Non-functional**: no provider block and no credentials in any test file; every validated variable
and every precondition has an `expect_failures` run (enforced by a unit test); the module declares a
floor (`>= 6.0, < 7.0`), the example pins `6.8.0`.

## How it works

**A mock with defaults** (`tests/unit.tftest.hcl`):

```hcl
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::orders-artifacts-dev" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }   # Moto's default account
  }
}
```

**Plan-time assertions** read what the configuration sets:

```hcl
run "versioning_is_on_by_default" {
  command = plan
  assert {
    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"
    error_message = "versioning must default to Enabled"
  }
}
```

**Expected failures** (`tests/validation.tftest.hcl`) list the object whose rule must fail:

```hcl
run "prod_refuses_to_suspend_versioning" {
  command   = plan
  variables {
    environment        = "prod"
    versioning_enabled = false
  }
  expect_failures = [aws_s3_bucket.this]      # the precondition on that resource
}
```

**Per-run overrides** (`tests/overrides.tftest.hcl`): `override_data` gives `data.aws_caller_identity`
another account and `override_resource` fixes the bucket ARN for one run, while values the
configuration sets (the name) stay real.

| File | Runs | Plan | Apply | expect_failures |
|---|---|---|---|---|
| `unit.tftest.hcl` | 4 | 3 | 1 | 0 |
| `validation.tftest.hcl` | 5 | 5 | 0 | 4 |
| `overrides.tftest.hcl` | 1 | 0 | 1 | 0 |

Apply runs against a mock create nothing; at the end of each file Terraform "destroys" the mocked
state in reverse order.

## Run it

| Target | What it does |
|---|---|
| `make tf-test` | `terraform init` and `terraform test` in the module (10 runs) |
| `make tf-test-verbose` | the same, printing each run's plan |
| `make moto-up example moto-down` | apply and destroy `examples/moto` against Moto on `localhost:5000` |
| `make unit` / `make regression` / `make integration` / `make test` | the pytest levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf06_test_files.py` | `fmt` (test files included), section rules; three test files, every run asserts or expects a failure; every file mocks aws and configures no provider; every validated variable and the precondition are covered by `expect_failures`; mocked values equal Moto's |
| regression | `tests/regression/test_tf06_golden.py` | inventory; the catalogue of runs (command, asserts, expected failures, overrides) |
| integration | `tests/integration/test_tf06_terraform_test.py` | `Success! 10 passed, 0 failed.` without credentials; a broken module gives `9 passed, 1 failed` with the AES256 message; the module against Moto returns the mocked ARN and account id, and the prod precondition fires for real |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| A rule without a test | unit test: every validation and precondition needs an `expect_failures` run | keep that coverage test |
| Asserting a computed value at plan time | the encryption assertion lives in the apply run | assert on config values in plan, on computed values in a mocked apply |
| Mocks that do not match reality | the Moto apply compares ARN and account id with the mocks | one real run (emulator or sandbox) per module release |
| Tests that need credentials | env cleared in the test; no provider blocks in test files | `mock_provider`; separate integration suites with explicit providers |
| A test that never fails | the integration test breaks the module and expects a failure | mutate on purpose once in a while (or in CI, as here) |

## Real-world notes

* Module repositories run `terraform test` with mocks on every pull request (seconds) and a small
  set of real-apply tests nightly in a sandbox account, cleaned up by tags.
* Terratest (Go) remains common for tests that need to call the deployed thing (HTTP, SSH); `terraform
  test` covers most configuration logic without leaving HCL.
* `terraform test -junit-xml=report.xml` feeds CI test reports; `-filter=tests/validation.tftest.hcl`
  runs one file.
* Generated mock values are `0`, `false`, an empty collection or a random 8-character string, depending on
  the attribute's type; give `defaults` for anything an assertion or a downstream format check (ARN
  parsing, CIDR math) depends on.
