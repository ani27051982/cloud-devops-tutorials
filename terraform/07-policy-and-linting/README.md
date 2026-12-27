# Policy and linting: tflint, Checkov and OPA, each catching what the others cannot

Author: Animesh Kumar Dubey

> Terraform 1.17.3, tflint 0.66.0 with tflint-ruleset-aws 0.39.0, Checkov 3.4.15
> (`bridgecrew/checkov:3.4.15`), conftest v0.71.1 (`openpolicyagent/conftest:v0.71.1`), hashicorp/aws
> 6.8.0, Moto 5.2.7 for the real plans. Run `make test` from inside this folder.

Builds on [06-terraform-test](../06-terraform-test/) (rules inside one module). Next:
[08-import-and-moved-blocks](../08-import-and-moved-blocks/) (changing what Terraform manages without
destroying it).

![good/ and bad/ flow through tflint and Checkov on the source, then terraform show -json feeds Checkov's plan mode and conftest with the Rego policies](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  G[good/] --> TL[tflint<br/>terraform + aws rulesets]
  B[bad/] --> TL
  G --> CK[Checkov<br/>.checkov.yaml]
  B --> CK
  G -->|init + plan + show -json| P[plan JSON]
  B -->|init + plan + show -json| P
  P --> CK
  P --> OPA[conftest<br/>policy/terraform.rego]
```

## The problem

`terraform validate` only checks that a configuration is internally consistent. It accepts an
instance type that does not exist, a bucket anyone can read, SSH open to the internet, an untyped
variable nobody documented and a plan that deletes a bucket full of data. Reviewers miss these in
a 400-line diff, and they repeat in every team that copies the snippet.

Three kinds of automated check close the gap, and they see different things:

* **tflint** reads HCL. It knows Terraform conventions (the bundled terraform ruleset) and, with the
  aws plugin, provider facts such as valid instance types. No credentials, no plan.
* **Checkov** has hundreds of built-in security checks. It reads HCL or plan JSON.
* **OPA / conftest** runs your own rules, written in Rego, against plan JSON. Only a plan knows the
  final values after variables, modules and `for_each`, and the actions (a delete of a stateful
  resource).

`bad/` contains one deliberate mistake per rule; `good/` is the fixed version and passes all three.

## When to use it and when not to

| Tool | Use for | Not for |
|---|---|---|
| tflint, terraform ruleset | style and hygiene: naming, documented and typed variables, unused declarations, `required_version` | security posture |
| tflint, aws ruleset | values the provider would reject at apply time (instance types, regions) | anything that needs the account |
| Checkov | well-known security checks with no code to write | company rules (tag names, cost centres), changes between plans |
| conftest on plan JSON | your own rules, on final values and on actions | catching mistakes before `init` (it needs a plan) |
| None of these | | proving the infrastructure works (lessons 01-06 do that) |

Use an explicit list of checks (`.checkov.yaml` names seven). Running "all checks" means a new
Checkov release can fail an unchanged build with a check nobody chose.

## Requirements

**Functional (checked by the tests)**

* `good/` gives 0 tflint issues, passes all 7 chosen Checkov checks and has 0 conftest denials.
* `bad/` gives exactly these tflint issues: `terraform_required_version`, `terraform_documented_variables`,
  `terraform_typed_variables`, `terraform_unused_declarations`, `terraform_naming_convention`, and
  with the aws plugin `aws_instance_invalid_type` on `t2.superlarge`.
* `bad/` fails exactly the 7 chosen Checkov checks: CKV_AWS_20, 21, 23, 24, 79, 8 and CKV2_AWS_6.
* conftest denies 7 things in the bad plan: public ACL, SSH from `0.0.0.0/0`, missing `owner` and
  `cost-center` tags on three resources, IMDSv1, unencrypted root volume. A plan that replaces a
  bucket is denied as a stateful delete.
* The real plan of `bad/` (against Moto) produces the same 7 messages as the hand-written fixture
  `policy/testdata/bad-plan.json`, so the fast Rego tests test something real.

**Non-functional**: every tool and image is pinned; tflint's terraform rules, Checkov and the Rego
tests run offline; the aws ruleset is downloaded once by `tflint --init` (CI only, it needs GitHub).

## How it works

**tflint** (`.tflint.hcl`) enables the bundled terraform ruleset with the `recommended` preset, adds
three rules and pins the aws plugin:

```hcl
plugin "aws" {
  enabled = true
  version = "0.39.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}
```

**Checkov** (`.checkov.yaml`) runs only the listed checks, on HCL (`checkov -d bad`) and on plan JSON
(`checkov -f bad-plan.json --framework terraform_plan`). Graph checks such as CKV2_AWS_6 (a bucket
without a public access block) need the whole folder; the integration test compares only the three
single-resource checks that also work on a plan (CKV_AWS_24, CKV_AWS_79 and CKV_AWS_8).

**conftest** evaluates `deny` rules in `policy/terraform.rego` against `resource_changes`:

```rego
deny contains msg if {
	some rc in writes
	rc.type == "aws_security_group"
	some rule in rc.change.after.ingress
	allows_ssh(rule)
	some key in {"cidr_blocks", "ipv6_cidr_blocks"}
	some cidr in rule[key]
	cidr in {"0.0.0.0/0", "::/0"}
	msg := sprintf("%s: SSH (22) is open to %s", [rc.address, cidr])
}

allows_ssh(rule) if {
	rule.from_port <= 22
	rule.to_port >= 22
}

allows_ssh(rule) if rule.protocol == "-1" # every protocol and port; from_port and to_port are 0
```

A security group that allows every protocol (`-1`) opens SSH without naming port 22, and `::/0` is the
whole internet over IPv6; a rule that only looked for port 22 and `0.0.0.0/0` would pass both.

Values that are "known after apply" are missing from `after`. The rules that need a value (tags, IMDSv2,
encryption) treat "unknown" as "not compliant": an instance whose metadata options are not set in the
configuration fails the IMDSv2 rule. The ACL and SSH rules look for a bad value, so they cannot deny one
that the plan does not know yet. `policy/terraform_test.rego` has 11 Rego unit tests; `policy/testdata/` holds three small plan
documents (good, bad, a bucket replacement) so the policies are tested in milliseconds without a
provider.

| Problem in `bad/` | tflint | Checkov | conftest |
|---|---|---|---|
| no `required_version`, untyped/undocumented/unused variable, `Reports` name | yes | | |
| `t2.superlarge` | yes (aws plugin) | | |
| `public-read` ACL | | CKV_AWS_20 | yes |
| no versioning, no public access block | | CKV_AWS_21, CKV2_AWS_6 | |
| SSH from `0.0.0.0/0`, rule without description | | CKV_AWS_24, CKV_AWS_23 | yes (SSH) |
| IMDSv1, unencrypted root volume | | CKV_AWS_79, CKV_AWS_8 | yes |
| missing `owner` / `cost-center` tags | | | yes |
| plan deletes a bucket | | | yes |

## Run it

| Target | What it does |
|---|---|
| `make tflint DIR=bad` | `tflint --init` then both rulesets on `bad/` (or `DIR=good`) |
| `make checkov DIR=bad` | Checkov with `.checkov.yaml` on the folder |
| `make policy-verify` | the 11 Rego unit tests |
| `make policy-fixtures` | conftest on the good and bad fixture plans |
| `make policy-plan DIR=bad` | a real plan as JSON (needs registry access and Moto for the endpoint), then conftest |
| `make unit` / `make regression` / `make integration` / `make test` | the pytest levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf07_linters.py` | `fmt`; section rules on `good/` and that `bad/` breaks them; tflint terraform rules on both folders; the aws ruleset flags `t2.superlarge` (skipped offline); Checkov passes good and fails bad on exactly the chosen checks; `conftest verify`; the pinned plugin and check list |
| regression | `tests/regression/test_tf07_golden.py` | inventory; conftest messages per fixture; Checkov failures on `bad/`; tflint findings with file and line |
| integration | `tests/integration/test_tf07_real_plans.py` | real `terraform plan` of both folders against Moto: good has no denials, bad has the same 7 as the fixture; Checkov plan mode agrees on the single-resource checks |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| A new Checkov release adds checks and fails the build | `.checkov.yaml` lists checks explicitly; a unit test pins the list | upgrade Checkov on purpose and review new checks |
| Policies written against an imagined plan shape | the integration test compares the real bad plan with the fixture | regenerate fixtures from real `show -json` output |
| A rule that silently passes on unknown values | IMDSv2 and encryption rules require the value to be present | treat "known after apply" as non-compliant where it matters |
| A plugin version that floats | `.tflint.hcl` pins 0.39.0; a unit test checks it | pin every plugin, commit `.tflint.hcl` |
| Skipping a check with an inline comment | not used here | allow `#checkov:skip=` only with a reason and review it like code |

## Real-world notes

* Run tflint and Checkov in pull requests before `init`; run conftest after `plan` in the same job
  that later applies, so the policy sees the exact plan file that will be applied.
* Terraform Cloud/Enterprise has Sentinel and OPA policy sets; Spacelift and env0 run OPA on plans.
  The Rego here is portable to those with small changes to the input path.
* Keep a small `testdata/` of plan JSON per rule; regenerate it when the provider changes the plan
  shape (the integration test tells you when).
