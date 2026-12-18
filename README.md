# Cloud and DevOps tutorials: Docker, Kubernetes, Helm, Terraform, CI/CD, AWS, Azure and GCP

[![Foundation](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/foundation.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/foundation.yml)
[![Docker](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)
[![Kubernetes](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml)
[![Helm](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml)
[![Terraform](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/terraform.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/terraform.yml)
[![CI/CD](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)
[![AWS](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)
[![Azure](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)
[![GCP](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml/badge.svg?branch=main)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

[![foundation coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/foundation.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/foundation.yml)
[![kubernetes coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/kubernetes.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml)
[![helm coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/helm.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/helm.yml)
[![terraform coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/terraform.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/terraform.yml)
[![docker coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)
[![cicd coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)
[![aws coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)
[![azure coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)
[![gcp coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)
[![orders (Go) coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/foundation--apps-orders-go.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/foundation.yml)
[![orders (Java) coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--apps-orders-java.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)
[![orders (Python) coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/docker--apps-orders-python.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/docker.yml)
[![testkit and diagrams coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/foundation--tools.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/foundation.yml)

![Docker](https://img.shields.io/badge/Docker-BuildKit-2496ED?logo=docker&logoColor=white)
![Kubernetes](https://img.shields.io/badge/Kubernetes-1.34%20on%20kind-326CE5?logo=kubernetes&logoColor=white)
![Helm](https://img.shields.io/badge/Helm-4-0F1689?logo=helm&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-1.17-844FBA?logo=terraform&logoColor=white)
![OpenTofu](https://img.shields.io/badge/OpenTofu-1.13-FFDA18?logo=opentofu&logoColor=black)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-CI%2FCD-2088FF?logo=githubactions&logoColor=white)
![Argo](https://img.shields.io/badge/Argo-CD%20%C2%B7%20Rollouts-EF7B4D?logo=argo&logoColor=white)
![AWS](https://img.shields.io/badge/AWS-Moto-FF9900?logo=amazonwebservices&logoColor=white)
![Azure](https://img.shields.io/badge/Azure-emulators-0078D4?logo=microsoftazure&logoColor=white)
![Google Cloud](https://img.shields.io/badge/Google%20Cloud-emulators-4285F4?logo=googlecloud&logoColor=white)
![Go](https://img.shields.io/badge/Go-1.27-00ADD8?logo=go&logoColor=white)
![Java](https://img.shields.io/badge/Java-21-ED8B00?logo=openjdk&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)

Author: Animesh Kumar Dubey

Advanced, runnable lessons on shipping one service, the **orders** API, from a Dockerfile to three clouds. Every lesson is a folder with a README, a diagram, a Makefile and three levels of tests (unit, integration, regression), and every section has its own GitHub Actions workflow. Nothing needs a cloud account or a secret: Kubernetes runs on [kind](https://kind.sigs.k8s.io/), and AWS, Azure and GCP run against local emulators (Moto, Azurite, the Cosmos DB and Service Bus emulators, the gcloud emulators and fake-gcs-server).

This repository picks up where [engineering-tutorials](https://github.com/ani27051982/engineering-tutorials) stops. That one covers data structures, algorithms, design patterns, system design and databases; the microservice patterns there (health checks, sidecars, blue/green, canary, tracing) are explained as code, and here they are run on real infrastructure.

## Sections

| Section | Lessons | What you build |
|---|---|---|
| [docker](docker/) | 8 | Cache-friendly, multi-stage, non-root images of the orders service in Go, Java and Python; signals and graceful shutdown; healthchecks; Compose; BuildKit secrets and multi-arch; tags versus digests |
| [kubernetes](kubernetes/) | 12 | Deployments, config, probes and zero-downtime rollouts, QoS, HPA, PDB and topology spread, a PostgreSQL StatefulSet, Jobs, Ingress and Gateway API, NetworkPolicy, RBAC and a Go operator with a CRD |
| [helm](helm/) | 6 | Chart anatomy, templates and helpers, a values schema, migration hooks, library charts and chart testing |
| [terraform](terraform/) | 10 | State, `for_each`, modules, remote state with locking, environments, `terraform test`, policy and linting, import and `moved`, drift and lifecycle, OpenTofu |
| [cicd](cicd/) | 8 | GitHub Actions anatomy, matrices and caching, reusable workflows, service containers, build-scan-push, canary with Argo Rollouts, GitOps with Argo CD, OIDC to the clouds |
| [cloud](cloud/) | 18 | Six lessons each for [AWS](cloud/aws/), [Azure](cloud/azure/) and [GCP](cloud/gcp/): identity, object storage, functions, messaging, a NoSQL database and containers, with a comparison of the three |

## The orders service

[apps/orders](apps/orders/contract.md) is one HTTP contract in [Go](apps/orders/go/), [Java](apps/orders/java/) and [Python](apps/orders/python/): `/orders`, liveness and readiness probes that report `STARTING`, `DRAINING` and `DB_DOWN`, `/version`, `/burn` for load, and Prometheus `/metrics`. It drains on SIGTERM, so every rollout lesson can measure dropped requests. The Go image (`orders:dev`, about 22 MB on distroless) is the one the Kubernetes, Helm and CI/CD lessons deploy.

## Run it

```bash
make setup                         # Python test dependencies (requirements-dev.txt)
make unit                          # every unit test, offline
make test SECTION=docker           # one section, all three levels
make cluster && make orders-image  # kind cluster (1 control plane, 2 zoned workers) with orders:dev loaded
cd kubernetes/03-probes-and-zero-downtime-rollouts && make test
```

Tools: Docker with BuildKit, Python 3.13, Go 1.27, Java 21, kind v0.33, kubectl, Helm 4, kustomize 5.8, Terraform 1.17. A test that needs a tool you have not installed is skipped on a laptop and fails in CI, so CI always runs everything.

## How the lessons are built

[CONTRIBUTING.md](CONTRIBUTING.md) has the folder shape, the twelve parts of every README, the test levels, golden files and diagrams. `tools/render_diagrams.py` draws each `docs/architecture.png` from a YAML file, and `tools/testkit.py` holds the shared Docker, kubectl and golden-file helpers.
