# GitOps with Argo CD: the cluster follows a Git repository, undoes manual changes and prunes what Git deletes

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-07-gitops-argocd.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> Kubernetes on kind v0.33.0, Argo CD v3.6.7 core install (`quay.io/argoproj/argocd:v3.6.7`), kustomize v5.8.3, a `git daemon` in `golang:1.27.5-bookworm`, image `orders:dev`. From this folder: `make test`; `make install-argocd git-server app status` sets it up by hand.

Builds on [05-build-scan-push](../05-build-scan-push/) (the image) and [06-progressive-delivery](../06-progressive-delivery/) (how a new version goes out once Git says so). Next: [08-oidc-to-cloud](../08-oidc-to-cloud/). Section index: [cicd/](../). Related: [leader election](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/leader-election) (a reconciler that converges on a declared state, like Argo CD's controller).

![A git daemon in namespace c07-git serves orders.git, seeded from gitops-repo/apps/orders; Argo CD's repo-server reads it over git:// and renders it with kustomize; the application controller, limited by the orders AppProject, syncs a Deployment and a Service into c07-orders, and undoes a manual scale to zero](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  G[(orders.git<br/>git daemon, c07-git)] -->|git://| R[argocd-repo-server<br/>kustomize build]
  R --> C[application-controller<br/>prune + selfHeal]
  P[AppProject orders] -.limits.-> C
  C -->|sync| L[c07-orders<br/>Deployment + Service]
  H[kubectl scale --replicas=0] -.drift.-> L
  C -.self-heal.-> L
```

Files: [argocd/kustomization.yaml](argocd/kustomization.yaml) (the install), [git-server/git-server.yaml](git-server/git-server.yaml), [gitops-repo/apps/orders](gitops-repo/apps/orders/) (what Git holds), [argocd-apps/project.yaml](argocd-apps/project.yaml) and [argocd-apps/application.yaml](argocd-apps/application.yaml).

## The problem

With push-based deploys, CI holds cluster credentials and runs `kubectl apply`. The cluster then drifts: someone scales a Deployment by hand during an incident and nobody scales it back; a resource deleted from the repository stays in the cluster forever; "what is running?" needs `kubectl`, not a look at Git. Every CI system with a kubeconfig is also a way into production.

GitOps turns it around: an agent in the cluster pulls the desired state from Git and keeps the cluster equal to it. Credentials stay in the cluster, every change is a commit with an author and a review, and a rollback is `git revert`.

## When to use it and when not to

Use it for anything long-lived in Kubernetes: services, platform components, cluster configuration. Use automated sync with `selfHeal` and `prune` for environments where Git must win; keep manual sync for production if your process needs a person to press the button.

**Do not** put secrets in the repository in plain text (use Sealed Secrets, SOPS or External Secrets). Do not use GitOps for things that change faster than people commit (autoscaled replica counts: leave `replicas` out of Git when an HPA owns it). Do not grant the default project: give each team an `AppProject` with the repositories, namespaces and kinds it may use.

## Requirements

**Functional**

- Argo CD core (controllers, repo server, Redis; no API server or UI) installed from the v3.6.7 manifest with pinned images.
- A Git server in the cluster serves `orders.git`, whose first commit is `gitops-repo/apps/orders`.
- The Application syncs `apps/orders` on `main` into `c07-orders`: `Synced` and `Healthy` at that commit, 2 ready replicas.
- A manual `kubectl scale --replicas=0` is undone by self-heal; a commit setting 3 replicas is applied after a refresh; a commit that removes the Service from the kustomization deletes it (prune).

**Non-functional**

- The project allows one repository, one destination namespace and two kinds; `check_app.py` checks that before Argo CD does.
- The Git server runs as user 1000, read-only root file system, read-only for clients (no `receive-pack`).
- The install is applied server-side (the ApplicationSet CRD is too large for a client-side apply).

## How it works

**The Application** (`argocd-apps/application.yaml`):

```yaml
spec:
  project: orders
  source:
    repoURL: git://git-server.c07-git.svc.cluster.local/orders.git
    targetRevision: main
    path: apps/orders
  destination:
    server: https://kubernetes.default.svc
    namespace: c07-orders
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

The repo server lists the branch (`ls-remote`), fetches the commit, runs `kustomize build apps/orders`; the controller compares the result with the live objects. With `selfHeal`, a difference caused by a change in the cluster triggers a sync within seconds; with `prune`, objects no longer in Git are deleted. Changes in Git are noticed at the next poll (every 3 minutes by default) or at once when the Application gets the annotation `argocd.argoproj.io/refresh=normal`, which is what a Git webhook does.

**The project** (`argocd-apps/project.yaml`) is the security boundary: `sourceRepos`, `destinations` and `namespaceResourceWhitelist` say what this Application may touch. With no `clusterResourceWhitelist` a project allows no cluster-scoped kind, but with no `namespaceResourceWhitelist` it allows every namespaced one. `scripts/check_app.py` applies the same rules to the files (whitelists, blacklists, `*` and `!` patterns), plus the lesson's policy (automated, prune, self-heal, a named branch), and names each mistake in one sentence.

**The Git server** (`git-server/git-server.yaml`): an init container commits the files of ConfigMap `orders-gitops-seed` and makes a bare repository; the main container runs `git daemon --export-all --base-path=/srv/git`. The image is `golang:1.27.5-bookworm` because Debian's git package includes `git daemon` and Alpine's `alpine/git` image does not. `scripts/git-commit.sh` clones inside the pod, runs a change, commits and pushes to the bare repository, and prints the commit, as a merged pull request would.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make check` | `check_app.py` on the files |
| `make install-argocd`, `make git-server`, `make app` | the setup the integration test does |
| `make status`, `make drift`, `make scale-in-git` | watch a sync, a self-heal and a change from Git |
| `make clean` | remove the Application, the project and both namespaces |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c07_gitops.py` | kubeconform with the Argo CD CRD schemas (7 objects); the rendered install uses `argocd:v3.6.7`, pins every image, has no `argocd-server`, has the three CRDs and puts namespaced objects in `argocd`; the Application can sync under its project; `check_app.py` names six mistakes (another repository, another namespace, a kind outside the whitelist, no self-heal, no prune, `HEAD`); the repoURL points at the Git server's Service on 9418; the Git server is unprivileged and read-only; shellcheck on `git-commit.sh` |
| regression | `tests/regression/test_c07_render_golden.py` | what Argo CD renders from `apps/orders` equals `golden/orders.yaml` |
| integration | `tests/integration/test_c07_argocd.py` | on kind: Synced and Healthy at the Git server's first commit with 2 ready replicas; a manual scale to 0 is undone; a commit to 3 replicas is synced at the new revision; a commit dropping the Service prunes it |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Manual change during an incident | without self-heal: `OutOfSync` until someone syncs; with it: the change is undone in seconds | change Git, or pause auto-sync on purpose and say so |
| HPA and `replicas` in Git | the replica count flaps between Git and the autoscaler | leave `replicas` out of Git, or ignore it with `ignoreDifferences` |
| Application in the `default` project | any repository, any namespace, cluster-scoped kinds | an `AppProject` per team (this lesson's `check_app.py`) |
| `targetRevision: HEAD` | the Application follows whatever the server calls the default branch | name the branch or a tag |
| Client-side apply of the install | `metadata.annotations: Too long` on the ApplicationSet CRD | `kubectl apply --server-side` |
| Prune of something still needed | a Service disappears when a file is moved | review the diff; `Prune=false` annotation on objects that must stay |
| No webhook | changes take up to 3 minutes to arrive | a Git webhook, or the refresh annotation in CI |

## Real-world notes

- Teams usually keep application code and deployment manifests in different repositories: CI builds and pushes the image, then commits the new tag to the config repository (or Argo CD Image Updater does), and Argo CD deploys it.
- One Argo CD per cluster ("core" mode, like here) keeps credentials local; one central Argo CD for many clusters gives one view but holds credentials for all of them. Large organisations use ApplicationSets to stamp out one Application per cluster or per team.
- Argo CD and Argo Rollouts work together: Git changes the Rollout's image, the Rollout runs the canary, and Argo CD reports the Rollout's health.
