# One Go binary, five ways to start it: which process is PID 1 decides whether SIGTERM drains or kills.
# Author: Animesh Kumar Dubey
#
# Build one target from the repository root, e.g.
#   docker build -f docker/04-signals-and-graceful-shutdown/Dockerfile --target shell-form \
#     -t cdt-docker/signals:shell-form apps/orders/go
# `make images` builds all five. The last stage (exec-form) is the default and the right answer.

FROM golang:1.27 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY *.go ./
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/orders .

# Wrong 1: shell form. Docker runs ["/bin/sh", "-c", "<the line>"]. Because of the pipe the shell
# stays as PID 1; PID 1 ignores SIGTERM unless it installs a handler, and sh does not forward it.
FROM busybox:1.37.0 AS shell-form
COPY --from=build /out/orders /orders
USER 65532:65532
CMD /orders 2>&1 | tee /tmp/orders.log

# Wrong 2: a wrapper script that starts the app as a child instead of replacing itself.
FROM busybox:1.37.0 AS script-no-exec
COPY --from=build /out/orders /orders
COPY --chmod=755 <<'EOF' /entrypoint.sh
#!/bin/sh
set -e
echo "preparing orders ${APP_VERSION:-dev}"
/orders "$@"
EOF
USER 65532:65532
ENTRYPOINT ["/entrypoint.sh"]

# Fixed script: `exec` replaces the shell, so the app becomes PID 1 and receives SIGTERM itself.
FROM busybox:1.37.0 AS script-exec
COPY --from=build /out/orders /orders
COPY --chmod=755 <<'EOF' /entrypoint.sh
#!/bin/sh
set -e
echo "preparing orders ${APP_VERSION:-dev}"
exec /orders "$@"
EOF
USER 65532:65532
ENTRYPOINT ["/entrypoint.sh"]

# tini as PID 1: forwards SIGTERM to the app and reaps zombies (what `docker run --init` adds).
FROM gcr.io/distroless/static-debian12:nonroot AS tini
ADD --checksum=sha256:c5b0666b4cb676901f90dfcb37106783c5fe2077b04590973b885950611b30ee --chmod=755 \
    https://github.com/krallin/tini/releases/download/v0.19.0/tini-static-amd64 /tini
COPY --from=build /out/orders /orders
USER 65532:65532
ENTRYPOINT ["/tini", "--", "/orders"]

# Right: exec form. The app is PID 1, installs its SIGTERM handler, drains and exits 0.
FROM gcr.io/distroless/static-debian12:nonroot AS exec-form
COPY --from=build /out/orders /orders
USER 65532:65532
STOPSIGNAL SIGTERM
ENTRYPOINT ["/orders"]
