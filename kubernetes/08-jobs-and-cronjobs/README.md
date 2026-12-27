# Jobs and CronJobs: Indexed parallel work, bounded retries, fail-fast policies and a CronJob run by hand

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), `batch/v1` Job and CronJob, kustomize v5.8.3, `curlimages/curl:8.11.1` and `busybox:1.37.0` as the workers, the shared `orders:dev` image as the service they call. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (the orders Service the jobs call). Related in engineering-tutorials: [job-scheduler](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/full-systems/job-scheduler) (how a scheduler like the CronJob controller is built) and [retry-backoff](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/retry-backoff) (the backoff the Job controller applies).

![Three Jobs applied at once: seed-orders completes 6 indexes, doomed fails after 3 pods with BackoffLimitExceeded, bad-config fails after 1 pod through its podFailurePolicy; a manual run of the CronJob logs orders=6](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  A[kubectl apply -k jobs] --> S[seed-orders<br/>Indexed 6, parallel 3] -->|POST x6| O[orders]
  S --> C1[Complete<br/>indexes 0-5]
  A --> D[doomed<br/>exit 1, backoffLimit 2] --> F1[Failed: BackoffLimitExceeded<br/>3 pods]
  A --> B[bad-config<br/>exit 42] --> F2[Failed: PodFailurePolicy<br/>1 pod]
  CJ[CronJob orders-digest<br/>0 6 * * * UTC, Forbid] -->|create job --from| M[digest-manual] -->|GET /orders| O
  M --> L[log: orders=6]
```

## The problem

Work that runs to completion does not fit a Deployment: a Deployment restarts a container that exits 0, forever. Running it with `kubectl run` or a bare Pod has the opposite problem: a node failure loses the work and nobody retries it. A Job retries, but its defaults bite: `backoffLimit` is 6 with exponential backoff (10 s, 20 s, 40 s ... capped at 10 minutes), so a job that can never succeed (a bad config, a missing table) spends about 10 minutes and 7 pods failing before anyone hears about it; without `activeDeadlineSeconds` a hung job runs forever; without `ttlSecondsAfterFinished` finished Jobs and pods pile up in etcd (a CronJob every minute leaves 1,440 a day if its history limits are raised carelessly). CronJobs add scheduling problems: the schedule was in the controller manager's time zone before `timeZone` existed, a slow run overlaps the next one unless `concurrencyPolicy` says otherwise, and after a controller outage the CronJob starts one run, for the most recent missed schedule, and the earlier missed ones never run (past 100 missed schedules it also records a warning event).

## When to use it and when not to

**Use a Job when** work has an end: migrations, backfills, batch imports, report generation, one-off maintenance. Use **Indexed** completion mode when the work splits into N known shards (file N, partition N, tenant N).

**Use a CronJob when** that work repeats on a clock: nightly digests, cleanup, certificate checks, exports.

**Use something else when**

- work arrives continuously (a queue): a Deployment of consumers scaled on queue depth (KEDA) is cheaper than a Job per message;
- runs need dependencies, fan-in, retries per step and a UI: Argo Workflows, Airflow, Temporal;
- the schedule must be exact to the second, or a missed run must never be skipped: CronJob is best-effort (it can miss or, rarely, run twice); design jobs to be idempotent.

## Requirements

**Functional**

- `seed-orders`: `completionMode: Indexed`, `completions: 6`, `parallelism: 3`; each pod creates `seed-<index>`; curl retries connection errors inside the pod;
- `doomed`: always exits 1, `backoffLimit: 2`;
- `bad-config`: exits 42; `podFailurePolicy` fails the Job on exit code 42 and ignores pods disrupted by drains or preemption;
- `orders-digest` CronJob: `0 6 * * *` in `Etc/UTC`, `concurrencyPolicy: Forbid`, `startingDeadlineSeconds: 300`, history 3 successful and 1 failed;
- every Job (and the CronJob's template) has `activeDeadlineSeconds` and `ttlSecondsAfterFinished`, `restartPolicy: Never`, non-root, read-only root filesystem.

**Non-functional (measured on kind)**

- `seed-orders` completes with `succeeded: 6` and `completedIndexes: 0-5`;
- `kubectl create job --from=cronjob/orders-digest` completes and logs `orders=6`, with the `cronjob.kubernetes.io/instantiate: manual` annotation;
- `doomed` ends `Failed` with reason `BackoffLimitExceeded` after exactly 3 failed pods;
- `bad-config` ends `Failed` with reason `PodFailurePolicy` after exactly 1 failed pod.

## How it works

| File | What it is |
|---|---|
| [`k8s/orders.yaml`](k8s/orders.yaml) | one orders pod and its Service |
| [`k8s/cronjob-digest.yaml`](k8s/cronjob-digest.yaml) | the CronJob |
| [`jobs/seed-orders.yaml`](jobs/seed-orders.yaml), [`jobs/doomed.yaml`](jobs/doomed.yaml), [`jobs/bad-config.yaml`](jobs/bad-config.yaml) | the three Jobs |

Indexed parallelism:

```yaml
spec:
  completions: 6
  parallelism: 3
  completionMode: Indexed
  backoffLimit: 3
      ...
      curl -sf --retry 10 --retry-connrefused --retry-delay 2 \
        -X POST http://orders/orders -d "{\"item\": \"seed-${JOB_COMPLETION_INDEX}\", \"quantity\": 1}"
```

Each pod gets `JOB_COMPLETION_INDEX` (and the annotation `batch.kubernetes.io/job-completion-index`); the controller runs at most 3 at a time and creates a replacement only for an index that has not succeeded. Retrying connection errors inside the pod (curl's `--retry-connrefused`) is cheaper than a pod retry and keeps `backoffLimit` for real failures. `-f` turns an HTTP error into exit code 22, so a `400` fails the pod instead of silently "succeeding".

Two failure shapes:

| Job | Exit | Policy | Pods | Time to `Failed` |
|---|---|---|---|---|
| `doomed` | 1 | `backoffLimit: 2` | 3 (first + 2 retries) | about 35 s (10 s and 20 s backoff plus start-up) |
| `bad-config` | 42 | `podFailurePolicy: FailJob on 42` | 1 | a few seconds |
| either, without a policy and default `backoffLimit: 6` | | | 7 | about 10 minutes |

```yaml
  podFailurePolicy:
    rules:
      - action: FailJob
        onExitCodes: {containerName: check, operator: In, values: [42]}
      - action: Ignore
        onPodConditions: [{type: DisruptionTarget, status: "True"}]
```

The contract is between the program and the Job: the program exits with a dedicated code for "retrying will not help", and the Job stops. The `Ignore` rule is the other side: a pod evicted by a node drain or preempted gets the `DisruptionTarget` condition, and that failure does not count against `backoffLimit`.

The CronJob:

```yaml
  schedule: "0 6 * * *"
  timeZone: Etc/UTC
  concurrencyPolicy: Forbid
  startingDeadlineSeconds: 300
  jobTemplate:
    spec:
      activeDeadlineSeconds: 120
```

`Forbid` skips a run while the previous one is active; `activeDeadlineSeconds` guarantees the previous one ends, so `Forbid` cannot block the schedule forever. `startingDeadlineSeconds: 300` means a run that could not start within 5 minutes of its time (controller down, cluster upgrade) is skipped and counted as missed instead of firing late. `kubectl create job --from=cronjob/...` instantiates the same `jobTemplate` immediately: the standard way to test a CronJob or re-run a failed night.

## Run it

```bash
make deploy      # namespace orders-08: orders and the CronJob
make jobs        # the three Jobs; watch them with `make status`
make status      # Jobs with completions and conditions
make digest      # run the CronJob now and print its log
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_jobs_static.py`](tests/unit/test_jobs_static.py) | kubeconform strict (it caught a missing `status` in a pod condition rule); Indexed 6/3 with in-pod retries and `curl -f`; 3 pods for `backoffLimit: 2`; the FailJob rule names the container and the exit code it uses; every Job bounded and cleaned up; the CronJob's policy and history |
| regression | [`tests/regression/test_jobs_render.py`](tests/regression/test_jobs_render.py) | `k8s/` and `jobs/` renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_jobs_cluster.py`](tests/integration/test_jobs_cluster.py) | on kind: `succeeded 6`, indexes `0-5`; manual CronJob run logs `orders=6`; `doomed` is `BackoffLimitExceeded` after 3 pods; `bad-config` is `PodFailurePolicy` after 1 |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Hopeless job retried 6 times | 7 failed pods, 10 minutes until the alert | exit-code contract plus `podFailurePolicy` |
| Hung job | Job active for days; with `Forbid` the CronJob never runs again | `activeDeadlineSeconds` on every Job |
| Overlapping runs | two digests at once, double emails or row locks | `concurrencyPolicy: Forbid` (or `Replace`) |
| Finished Jobs pile up | thousands of Job and Pod objects, slow `kubectl get pods` | `ttlSecondsAfterFinished`, small history limits |
| Schedule in the wrong time zone | the 06:00 job runs at 06:00 UTC for a team in another zone | `timeZone` |
| Missed runs after an outage | one late run for the latest missed schedule, none for the others; past 100 a `TooManyMissedTimes` warning event | `startingDeadlineSeconds` decides how late a run may still start |
| Non-idempotent work | a retried pod creates duplicates (the seed job would create 7 orders if index 2 crashed after its POST) | idempotency keys, upserts; Indexed mode makes the shard explicit |
| Pod evicted during a drain counts as a failure | Job fails during node upgrades | `Ignore` on `DisruptionTarget` |

## Real-world notes

- Database migrations as Jobs are common (a Helm `pre-upgrade` hook or an Argo CD `PreSync` hook); they must be idempotent and safe to run twice, because "exactly once" is not something the Job controller promises.
- Indexed Jobs plus a headless Service (pods addressable as `job-name-<index>.<service>`) are how MPI and distributed training run on plain Kubernetes; `successPolicy` (GA in 1.33) lets a leader index decide when the whole Job succeeded.
- Large batch platforms put a queueing layer in front of Jobs (Kueue) so a burst of 1,000 Jobs waits for quota instead of overwhelming the scheduler and the cluster autoscaler.
- CronJob timing is best-effort: the controller checks every 10 s, a run can start a little late, and in rare controller failovers twice. Anything financial runs from a real scheduler with exactly-once bookkeeping, or makes the job idempotent.
