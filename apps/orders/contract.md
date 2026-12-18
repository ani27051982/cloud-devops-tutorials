# The orders service contract

Author: Animesh Kumar Dubey

Every lesson ships the same small service. The Go version (`go/`) is the one the
Kubernetes, Helm and CI/CD lessons deploy (image `orders:dev`); the Java (`java/`)
and Python (`python/`) versions exist so the Docker lessons can show how each
language is packaged. All three behave identically, and their unit tests check this
contract.

## HTTP

| Method and path | Answer |
|---|---|
| `GET /healthz/live` | `200 {"status":"UP"}` while the process can serve at all (also while draining) |
| `GET /healthz/ready` | `200 {"status":"UP"}` when ready; `503` with `STARTING` during `STARTUP_DELAY_SECONDS`, `DRAINING` after SIGTERM, `DB_DOWN` when the database does not answer |
| `GET /version` | `{"service":"orders","language":"go|java|python","version","greeting","hostname","store":"memory|postgres"}` |
| `GET /orders` | `200` and every order, by id |
| `POST /orders` | body `{"item": string 1-100 chars, "quantity": int 1-1000}`, unknown fields rejected; `201` with the order and `Location: /orders/{id}`; `400` otherwise |
| `GET /orders/{id}` | `200` with the order, `404` if missing, `400` if the id is not a number |
| `GET /burn?ms=N` | spins one CPU for N ms (1-2000, default 100); `{"burnedMs": N, "checksum": 0|1}` |
| `GET /metrics` | Prometheus text: `orders_http_requests_total{method,route,status}`, `orders_created_total`, `orders_inflight_requests` |

An order is `{"id": int, "item": string, "quantity": int, "createdAt": RFC 3339 UTC}`.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | HTTP port |
| `APP_VERSION` | `dev` | shown by `/version` (images set it from the build) |
| `GREETING` | `hello` | shown by `/version` (the ConfigMap lessons change it) |
| `STARTUP_DELAY_SECONDS` | `0` | readiness answers 503 this long after start |
| `DRAIN_DELAY_SECONDS` | `0` | after SIGTERM, keep serving (readiness 503) this long |
| `SHUTDOWN_GRACE_SECONDS` | `10` | then wait at most this long for in-flight requests |
| `DATABASE_URL` | empty | `postgres://user:pass@host:5432/db`; empty = in memory |

## Shutdown

On SIGTERM: readiness turns 503, the service keeps serving for `DRAIN_DELAY_SECONDS`,
stops accepting connections, waits up to `SHUTDOWN_GRACE_SECONDS` for in-flight
requests, logs `shutdown complete` and exits 0. Logs are JSON lines on stdout.

## Language differences

The three versions answer the same requests with the same status codes, bodies,
headers and metric names; these are the only differences, all on purpose:

| | Go (`go/`) | Java (`java/`) | Python (`python/`) |
|---|---|---|---|
| Framework | `net/http` | Spring Boot 3.5 (Tomcat), Java 21 | FastAPI on uvicorn, Python 3.13 |
| Store | memory or PostgreSQL | memory only: `DATABASE_URL` is read and ignored, `/version` says `memory` | memory only: `DATABASE_URL` is ignored (a warning is logged), `/version` says `memory` |
| Log line | slog JSON: `time`, `level`, `msg` | Spring Boot structured logging (logstash): `@timestamp`, `level`, `message` | `time`, `level`, `msg` (same keys as Go) |
| `createdAt` precision | nanoseconds | nanoseconds | microseconds |
| SIGTERM | `signal.Notify`, `http.Server.Shutdown` | own `TERM`/`INT` handler (the JVM default exits 143), then a graceful Tomcat shutdown | own handler around `uvicorn.Server` (uvicorn's re-raises the signal and exits 143) |
| Unit tests | `go test ./...` | `mvn -B test` (JUnit 5, MockMvc) | `pip install -r requirements-test.txt && python -m pytest` |
| Image | `go/Dockerfile` (`orders:dev`) | `docker/02-multi-stage-builds/java/Dockerfile` | `docker/02-multi-stage-builds/python/Dockerfile` |

`item` length is counted in bytes in Go and in characters in Java and Python, so
the three agree for ASCII items and differ only for long multi-byte ones.
