# ConfigMaps and Secrets: environment vs files, immutable hash-named objects that roll the pods

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), kustomize v5.8.3 (`configMapGenerator`, `secretGenerator`), busybox 1.37.0 for the sidecar, the shared `orders:dev` image. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (same Deployment and Service). [03](../03-probes-and-zero-downtime-rollouts/) makes the rollout that a config change triggers lossless; [11](../11-rbac-and-service-accounts/) limits who can read the Secret.

![Three files in Git become three hash-named immutable objects; the orders container reads the env ConfigMap once at start, the sidecar reads the mounted files; a change gives a new ReplicaSet, while a plain ConfigMap edit changes nothing](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  E[config/orders.env] -->|hash| CM1[orders-env-k4m8k7h6k2<br/>immutable]
  F[config/features.json] -->|hash| CM2[orders-files-...<br/>immutable]
  T[secrets/api-token.txt] -->|hash| S[orders-token-...<br/>Secret, mode 0440]
  CM1 -->|envFrom, read at start| A[orders container]
  CM2 -->|/etc/orders| R[config-reader sidecar]
  S -->|/var/run/secrets/orders| R
  E -.->|GREETING=hola| CM1b[orders-env-NEWHASH] --> RS[new ReplicaSet<br/>pods roll]
```

## The problem

The service reads `GREETING` from its environment. The environment of a running process never changes, so editing a ConfigMap that feeds it does nothing: the API server says `configmap/orders-plain patched`, and every pod keeps serving the old value until something restarts it. In the integration test the pods are unchanged 20 seconds after the edit (and would be forever). Then three things happen in real clusters: someone runs `kubectl rollout restart` and forgets the next time; a node reboot restarts half the pods, so for hours half the fleet runs the new value and half the old; and a rollback of the Deployment does not roll back the config, because the ConfigMap was edited in place and the old value is gone. Files mounted from a mutable ConfigMap are updated by the kubelet (within its sync period, one minute, plus the time its cache needs to see the change), but only an app that re-reads them notices, every pod notices at a different moment, and a `subPath` mount never updates at all. And every mutable ConfigMap is watched by every kubelet that mounts it: thousands of watches on the API server in a large cluster.

## When to use it and when not to

**Use generated, immutable, hash-named ConfigMaps when**

- configuration is read at start (environment, a config file parsed once): almost every service;
- you want a config change to go through the same rollout, readiness checks and rollback as a code change;
- you deploy from Git with kustomize, Helm (a checksum annotation on the pod template does the same) or Argo CD.

**Use something else when**

- the value must change without a restart (feature flags flipped many times a day): a flag service, or a mutable ConfigMap mounted as a directory with an app that watches it;
- the value is a real secret: keep it out of Git; the Secret object here is created from a file only because this is a demo. Use External Secrets, Sealed Secrets or the CSI secrets driver, and encryption at rest for etcd;
- the data is large (over 1 MiB, the object limit) or binary and changes often: an object store or a volume.

## Requirements

**Functional**

- `GREETING` and `SHUTDOWN_GRACE_SECONDS` come from `orders-env-<hash>` through `envFrom`; only contract variables are allowed in it.
- `features.json` is mounted read-only at `/etc/orders`; the token at `/var/run/secrets/orders/token` with mode `0440`, readable by the non-root group through `fsGroup: 65532`.
- Every generated object is `immutable: true`; an edit is rejected by the API server.
- Changing `GREETING=hello` to `hola` in Git and re-applying gives a new ConfigMap name, a new pod template, replaces every pod, and `/version` returns `hola`. `kubectl rollout undo` brings `hello` back, because the old ConfigMap still exists.
- The anti-pattern (`broken/`): a plain ConfigMap edit is accepted, and 20 seconds later the pods are the same and still return `hello`; only a restart applies it.

**Non-functional**

- The token never appears in an environment variable or a log line (the sidecar prints its size, 27 bytes).
- All containers non-root, read-only root filesystem, no capabilities, no service account token.
- `kustomize build` is deterministic: the hashes in the golden files change only when content changes.

## How it works

| File | What it is |
|---|---|
| [`k8s/kustomization.yaml`](k8s/kustomization.yaml) | the generators and `generatorOptions: immutable: true` |
| [`k8s/config/orders.env`](k8s/config/orders.env), [`k8s/config/features.json`](k8s/config/features.json), [`k8s/secrets/api-token.txt`](k8s/secrets/api-token.txt) | the inputs |
| [`k8s/deployment.yaml`](k8s/deployment.yaml) | orders plus the `config-reader` native sidecar |
| [`broken/`](broken/) | the mutable, fixed-name ConfigMap |

The generators:

```yaml
generatorOptions:
  immutable: true
configMapGenerator:
  - name: orders-env
    envs:
      - config/orders.env
```

`kustomize build` emits `orders-env-k4m8k7h6k2` (a hash of the object's name and content; a changed value changes it, `immutable` does not) and rewrites every reference it knows (`configMapRef`, `configMap` volumes, `secretName`, `valueFrom`). The pod template now contains the hash, so a different value means a different template and the Deployment controller starts a normal rolling update. The old object is not deleted (kustomize has no state; `kubectl apply --prune` or Argo CD's pruning cleans up later), which is exactly what makes `rollout undo` work: the old ReplicaSet still points at an object that exists.

`immutable: true` does two things: the API server rejects any change to `data` (``Forbidden: field is immutable when `immutable` is set``), and kubelets stop watching the object, which removes load from the API server.

Environment versus files:

```yaml
          envFrom:
            - configMapRef:
                name: orders-env
      ...
      volumes:
        - name: token
          secret:
            secretName: orders-token
            defaultMode: 0440
```

Environment variables are visible to every process in the container, end up in crash dumps and `/proc/<pid>/environ`, and are often logged by frameworks at start. Files can carry permissions, can be large and structured, and can be updated in place for mutable objects. Rule used here: plain settings as environment, anything secret as a file with the tightest mode that works. `0440` plus `fsGroup: 65532` lets the non-root user (65532) read the token through its group; with the default `0644` any user in the container could read it.

The sidecar is an init container with `restartPolicy: Always` (native sidecars, GA since Kubernetes 1.33): it starts before the app and keeps running. It prints the features file and only the size of the token:

```sh
echo "features=$(tr -d '\n' < /etc/orders/features.json)"
echo "token-bytes=$(wc -c < /var/run/secrets/orders/token | tr -d ' ')"
```

The app image is distroless (no shell, no `cat`), so this is also the pattern for "what does the pod actually see?".

## Run it

```bash
make deploy         # namespace orders-02
make greeting       # GET /version through a port-forward
make change         # GREETING=hola in a temporary copy, apply, watch the rollout
make reader-logs    # what the sidecar sees
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_config_static.py`](tests/unit/test_config_static.py) | kubeconform strict for both variants; three hash-named immutable objects; the Deployment references exactly those names; changing `GREETING` offline changes only the env ConfigMap's name in the template; token mode 0440, fsGroup, read-only mounts, never an env var, never printed; native sidecar; env keys are contract variables |
| regression | [`tests/regression/test_config_render.py`](tests/regression/test_config_render.py) | rendered `k8s/` and `broken/`, hashes included, equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_config_cluster.py`](tests/integration/test_config_cluster.py) | on kind: greeting `hello`; sidecar sees the file and 27 token bytes; editing the generated ConfigMap is refused; `hola` in Git replaces every pod and `/version` says `hola`; undo restores the old name and `hello`. Broken: the edit is accepted, pods unchanged after 20 s, still `hello`; after `rollout restart`, `hola` |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| ConfigMap edited in place, consumed as env | nothing changes; after the next node reboot half the pods differ | generated names (this lesson) or a checksum annotation on the template |
| `subPath` mount of a ConfigMap key | the file never updates, even for mutable objects | mount the directory, or roll the pods (hash names) |
| Old generated objects pile up | hundreds of `orders-env-*` ConfigMaps | prune with your CD tool (Argo CD prune, `kubectl apply --prune -l ...`), keep as many as `revisionHistoryLimit` |
| Referenced ConfigMap missing | pod stuck in `CreateContainerConfigError` (used as environment) or `ContainerCreating` with `FailedMount` events (used as a volume) | apply generated objects in the same `kustomize build` as the Deployment; never hand-create them |
| Secret committed to Git | it is in the history forever, base64 is not encryption | External Secrets / Sealed Secrets / CSI driver; rotate anything that leaked |
| Secret file readable by everyone | `defaultMode` 0644 default | `0440` (or `0400`) plus `fsGroup` |
| Token printed in logs or env | `kubectl describe`, log aggregation, crash reports | mount as a file, log sizes or hashes only |

## Real-world notes

- Helm users get the same effect with `checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}` on the pod template; Argo CD and Flux apply kustomize generators natively, and both prune the old objects after a successful sync.
- Immutable ConfigMaps and Secrets were introduced to cut kubelet watch load: a kubelet keeps one watch per object its pods use, so in a cluster with 10,000 pods each mounting 3 objects that is up to 30,000 fewer watches.
- Some teams deliberately keep one mutable ConfigMap per service for "live" settings, with a reloader (Stakater Reloader) that triggers a rollout on change. That is the same idea as hash names, implemented by a controller instead of at build time.
- Secrets are stored unencrypted in etcd (the base64 is only how the API shows them) unless the API server has an `EncryptionConfiguration` (or a KMS plugin); managed clusters usually enable it, kind does not.
- Size matters: a ConfigMap is capped at 1 MiB, and every one is cached by every controller that lists ConfigMaps. Big reference data belongs in an image or an object store.
