# OpenTofu: the same configuration under the open-source fork, with state encrypted at rest

Author: Animesh Kumar Dubey

> Terraform 1.17.3 and OpenTofu 1.13.2 (state encryption needs 1.7+, variables in the encryption block
> 1.8+), hashicorp/local 2.5.3, hashicorp/random 3.7.2. Run `make test` from inside this folder; the
> OpenTofu tests skip on a machine without `tofu`.

Builds on [04-remote-state-and-locking](../04-remote-state-and-locking/) (who can read the state) and
every earlier lesson (all of them are plain HCL that OpenTofu also runs). This is the last lesson of
the section; the [section index](../README.md) lists them all.

![The same *.tf files go to Terraform (registry.terraform.io, plain JSON state) and to OpenTofu, which also reads encryption.tofu and writes encrypted state](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  TF[*.tf] --> T[Terraform 1.17.3<br/>registry.terraform.io]
  TF --> O[OpenTofu 1.13.2<br/>registry.opentofu.org]
  ENC[encryption.tofu] --> O
  T --> S1[terraform.tfstate<br/>plain JSON]
  O --> S2[terraform.tfstate<br/>encrypted_data]
```

## The problem

In 2023 HashiCorp moved Terraform to the Business Source License. The Linux Foundation fork,
OpenTofu, kept the MPL licence and the same language, state format (up to the fork) and providers.
Teams now face two questions: can our code run under both, and what does each offer that the other
does not?

The most visible OpenTofu-only feature solves an old Terraform problem: **the state file holds every
attribute in clear text**, `sensitive = true` included (lesson 02 showed the token in the state).
Anyone who can read the state bucket can read the database password. Terraform relies on the
backend's encryption at rest and access control; OpenTofu can encrypt the state and plan files
themselves before they leave the machine.

## When to use it and when not to

| Choice | Use when | Avoid when |
|---|---|---|
| OpenTofu | you want an MPL-licensed tool, state encryption, or OpenTofu-only features (`-exclude`, provider `for_each`) | you depend on HCP Terraform / Terraform Enterprise features |
| Terraform | you use HCP Terraform, Sentinel, or vendor support contracts | the licence terms are a problem for your use |
| Code that runs under both | libraries of modules, or while migrating | you need a feature only one tool has (keep it in `*.tofu` files) |
| State encryption | state holds secrets and many people or systems can read the backend | you cannot manage the key; a lost passphrase is a lost state |

## Requirements

**Functional (checked by the tests)**

* From the same `*.tf` files, Terraform and OpenTofu produce the same normalised plan (one golden
  file, checked with both binaries).
* Terraform ignores `encryption.tofu`: its state is plain JSON and contains the generated password.
* OpenTofu writes a state with `encrypted_data` and no `resources`; neither the password nor the
  server name appear in it; its plan file is not a plain zip archive.
* With the passphrase OpenTofu reads its state normally; with a wrong passphrase it fails; a
  passphrase shorter than 16 characters is rejected by validation.
* Terraform cannot list the resources of the encrypted state.

**Non-functional**: no OpenTofu-only syntax in any `*.tf` file (unit test), so the code stays
portable; `tofu fmt` checks the `*.tofu` file, which `terraform fmt` skips; the passphrase comes from
`TF_VAR_state_passphrase`, never from a file in the repository.

## How it works

OpenTofu loads `*.tf` and `*.tofu`; when `x.tf` and `x.tofu` both exist it uses `x.tofu`. Terraform
loads only `*.tf`. Putting OpenTofu-only settings in a `.tofu` file keeps one directory valid for both.

```hcl
terraform {
  encryption {
    key_provider "pbkdf2" "main" {
      passphrase = var.state_passphrase   # from TF_VAR_state_passphrase
    }
    method "aes_gcm" "main" {
      keys = key_provider.pbkdf2.main
    }
    state {
      method   = method.aes_gcm.main
      enforced = true                     # never write a plain state by mistake
    }
    plan {
      method   = method.aes_gcm.main
      enforced = true
    }
  }
}
```

| | Terraform 1.17.3 | OpenTofu 1.13.2 |
|---|---|---|
| Licence | BUSL 1.1 | MPL 2.0 |
| Default registry | registry.terraform.io | registry.opentofu.org |
| `hashicorp/local` | same source, separate release checksums (lock files differ) | |
| State / plan encryption | no (backend encryption only) | yes: pbkdf2, AWS KMS, GCP KMS, OpenBao key providers |
| `*.tofu` files | ignored | read, and override a same-named `*.tf` |
| `terraform test`, `import`/`moved`/`removed`, `check` | yes | yes (`tofu test`) |

Other key providers (AWS KMS, GCP KMS, OpenBao) replace the passphrase with a managed key; the
`method` and `state` blocks stay the same. To encrypt an existing state, leave `enforced` out, add a
`method "unencrypted"` as `fallback` for one apply, then remove the fallback and set `enforced = true`:
OpenTofu rejects the unencrypted method while `enforced` is set, as a fallback too.

## Run it

| Target | What it does |
|---|---|
| `make tf-apply` | apply with Terraform in `.work/terraform` |
| `make tofu-apply` | apply with OpenTofu in `.work/tofu` (uses `TF_VAR_state_passphrase`) |
| `make show-state` | print the start of both state files: plain JSON versus `encrypted_data` |
| `make tofu-fmt` | `tofu fmt -check` including `encryption.tofu` |
| `make unit` / `make regression` / `make integration` / `make test` | the pytest levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf10_config.py` | `terraform fmt` and `tofu fmt`; section rules; no OpenTofu-only settings in `*.tf`; state and plan encryption enforced; passphrase from a sensitive variable without default, at least 16 characters |
| regression | `tests/regression/test_tf10_golden.py` | inventory; the same golden plan from Terraform and from OpenTofu |
| integration | `tests/integration/test_tf10_opentofu.py` | plain Terraform state with the password; encrypted OpenTofu state and plan; wrong passphrase fails; Terraform cannot read the encrypted state; short passphrase rejected |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Lost passphrase or key | a wrong passphrase fails the plan | keep keys in a KMS or secret manager with backup; prefer a KMS key provider |
| Running Terraform on an OpenTofu-encrypted state | Terraform cannot read it | pin the tool per directory (`.terraform-version`, `.opentofu-version`, CI) |
| OpenTofu-only syntax in `*.tf` breaks Terraform | unit test forbids it | keep it in `*.tofu` files |
| Lock files from one tool used by the other | lock files are not committed in this repository | generate `.terraform.lock.hcl` per tool, or keep one tool per directory |
| Encryption turned on for part of a team only | `enforced = true` refuses to write plain state | migrate with a `fallback` and without `enforced`, then remove the fallback and set `enforced` |

## Real-world notes

* Migration from Terraform 1.5.x is usually: install OpenTofu, `tofu init` (new registry,
  new lock file), `tofu plan` must show no changes, then switch CI. From later Terraform
  versions, follow the OpenTofu migration guide for that version and rehearse on a copy of the state.
* Module libraries often test with both tools in CI, as this lesson's regression test does.
* State encryption complements backend encryption (SSE on S3, lesson 04): the backend protects the
  bucket, OpenTofu protects the file wherever it is copied (laptops, CI artifacts, backups).
* Related in engineering-tutorials:
  [idempotency keys](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/idempotency-keys)
  (plan, then apply exactly that plan, is the same idea at infrastructure level).
