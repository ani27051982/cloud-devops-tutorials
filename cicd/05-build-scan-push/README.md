# Build, scan, push: one image built once, gated on fixable CRITICAL findings, with an SBOM, pushed only from main or a tag

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-05-build-scan-push.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> docker/build-push-action@v6 (buildx), aquasec/trivy:0.77.0, anchore/syft:v1.58.0, docker/metadata-action@v5, registry:3.1.4 for the tests, Python 3.13. From this folder: `make test`; `make gate` runs the gate on every fixture, `make scan` and `make sbom` run Trivy and Syft on `orders:dev`.

Builds on [01-actions-anatomy](../01-actions-anatomy/) (publish only from `main` or a tag) and [03-reusable-workflows-and-composite-actions](../03-reusable-workflows-and-composite-actions/) (a gate script with exit codes). Next: [06-progressive-delivery](../06-progressive-delivery/). Section index: [cicd/](../). Related: [SQL security](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/sql/security) (least privilege, the same rule as the read-only build job).

![The read-only build job builds with buildx, saves the image as a tarball, scans it with Trivy, gates on fixable CRITICAL findings, then writes an SPDX SBOM with Syft and uploads all three as an artifact; the push job, which alone has packages write and runs only on push, loads that tarball and pushes every tag](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph build [job build: contents read]
    B[buildx build<br/>cache type=gha] --> T[docker save orders.tar]
    T --> V[trivy --input<br/>--ignore-unfixed]
    V --> G{trivy_gate.py<br/>CRITICAL}
    G -->|pass| S[syft SPDX SBOM]
    S --> A[(artifact orders-image)]
  end
  A --> P[job push: packages write<br/>if event is push<br/>docker load + push-tags.sh]
```

The example workflow is [workflows/build-scan-push.yml](workflows/build-scan-push.yml); it never runs on this repository.

## The problem

Three things go wrong in a typical "build and push" job. It pushes from pull requests, so an unreviewed branch lands in the registry. It scans after pushing, so a vulnerable image is already pullable when the scan fails. And the gate is either off (`--exit-code 0` "for now") or too strict: failing on every HIGH finding, including ones with no fixed version, blocks every release for weeks, and teams then disable the scanner.

The image's dependencies also need a record. When the next critical library bug is announced, "which of our images contain pgx v5.12?" should be a search over stored SBOMs, not a rebuild of every image.

## When to use it and when not to

Use this shape for any image that is deployed: build once, scan the exact bytes, gate, then push the same bytes, with the write token only in the job that pushes. Gate on the severities you will actually fix within a release cycle; for most teams that is CRITICAL with a fix available.

**Do not** use the gate as the only control: scanners see packages, not whether the vulnerable function is reachable (Go's `govulncheck` answers that for Go code). Do not scan only at build time: an image without findings today has some next month, so scan the registry on a schedule too.

## Requirements

**Functional**

- `build` builds `apps/orders/go` with buildx (layer cache in the GitHub Actions cache), saves the image to `orders.tar`, scans that file with Trivy (`--scanners vuln --ignore-unfixed --format json`), gates, writes an SPDX JSON SBOM with Syft, and uploads the three files.
- The gate fails on a CRITICAL finding that has a fixed version and no unexpired allowlist entry; it prints a severity table to the step summary.
- `push` runs only for `push` events, loads the uploaded tarball, computes tags with `docker/metadata-action` (branch, SemVer, short SHA) and pushes each.

**Non-functional**

- `build` has a read-only token; only `push` has `packages: write`.
- The scanner and SBOM images are pinned by exact tag; scanner containers run as the runner's user.
- An allowlist entry needs an id, a reason and an expiry date.
- The gate's decisions are tested on fixture reports, not on the live CVE count.

## How it works

**Scan the saved image, not the daemon** (`trivy image --input`): no Docker socket in the scanner container, and the scanned file is the one that is uploaded and pushed.

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$RUNNER_TEMP:/work" -v "$HOME/.cache/trivy:/cache" \
  aquasec/trivy:0.77.0 image --cache-dir /cache --input /work/orders.tar \
  --scanners vuln --ignore-unfixed --format json --output /work/trivy.json
```

**The gate** (`scripts/trivy_gate.py`) reads the JSON report: each finding has `VulnerabilityID`, `PkgName`, `InstalledVersion`, `FixedVersion` and `Severity`. A finding blocks when its severity is in `--fail-on`, it has a fixed version, and no allowlist entry for that id and package is still valid:

```yaml
accepted:
  - id: CVE-0000-1001
    package: stdlib
    reason: the vulnerable function is not reachable from the orders binary (govulncheck)
    expires: 2099-12-31
```

The same finding in two files of the image (two Go binaries built with the same module) counts once. When an id is listed twice, the entry with the latest `expires` counts, so a renewal can be added next to the old one. Exit codes: 0 pass, 1 blocking findings, 2 unreadable report or allowlist, or a `--fail-on` that names no severity (an unset variable must not turn the gate off); a broken report never passes.

**Push the scanned bytes.** The push job downloads the artifact, `docker load`s it, and `push-tags.sh` tags and pushes it once per tag from `metadata-action`; both tags point at one manifest digest.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make lint` | actionlint and the repository rules |
| `make gate` | the gate on every fixture report, with exit codes |
| `make scan`, `make sbom` | Trivy plus gate, and Syft, on `orders:dev` (files in `/tmp/c05`) |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c05_pipeline.py` | actionlint and the rules; only `push` can write and only on push; the push job loads the scanned tarball and does not build again; pinned scanner images and scan flags; eight gate decisions (clean, fixable CRITICAL, unfixed CRITICAL, HIGH only, one finding in two binaries, allowlisted, expired entry, entry past its date); unfixed findings block without `--ignore-unfixed`; a wider CRITICAL,HIGH gate; CLI exit codes and summary for eight cases; the repository's allowlist is valid; shellcheck on `push-tags.sh` |
| regression | `tests/regression/test_c05_gate_golden.py` | every fixture's decision under three policies equals `golden/decisions.json`; the step summary text equals `golden/summary-critical-unfixed.md` |
| integration | `tests/integration/test_c05_image.py` | `push-tags.sh` pushes `orders:dev` to a local `registry:3.1.4` under two tags with one digest and the registry lists both; Trivy 0.77.0 writes a SchemaVersion 2 JSON report that includes the Go binary and the gate reads it (no count asserted); Syft writes an SPDX SBOM that lists `github.com/jackc/pgx/v5` |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Push before scan | a vulnerable image is pullable while the scan fails | scan the tarball, push it in a later job |
| Rebuild in the push job | the pushed digest differs from the scanned one | upload and `docker load` the same tar |
| Gate on HIGH including unfixed | releases blocked for weeks by findings nobody can fix | `--ignore-unfixed`, CRITICAL, scheduled scans for the rest |
| Allowlist without expiry | accepted findings stay accepted for years | required `expires`; expired entries block again |
| Trivy database download rate-limited | `TOOMANYREQUESTS` from the DB registry | cache `~/.cache/trivy`; a mirror (`--db-repository`) |
| Scanner as root on the runner's temp folder | files owned by root, later steps cannot delete them | `--user "$(id -u):$(id -g)"` |
| `:latest` scanner image | the gate's behaviour changes without a commit | pin the tag (`aquasec/trivy:0.77.0`) |

## Real-world notes

- Many teams push SBOMs and scan results as signed attestations next to the image (`actions/attest-build-provenance`, cosign) and verify them at deploy time with an admission policy.
- Registry-side scanning (GHCR, ECR, Artifact Registry, ACR) re-scans stored images as new CVEs are published; the CI gate stops new problems, the registry scan finds old images that became vulnerable.
- Allowlists live in the repository and need review like code; some teams use OpenVEX documents instead, so the "not affected" statement travels with the image.
