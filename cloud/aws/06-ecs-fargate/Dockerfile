# syntax=docker/dockerfile:1
# The orders image for ECS: orders:dev plus a static health-check binary (distroless has no curl).
# Author: Animesh Kumar Dubey
#
# Build orders:dev first (docker build -t orders:dev apps/orders/go). ECS ignores the
# HEALTHCHECK below and runs taskdef/orders.json's healthCheck instead; the two are kept
# identical by tests/unit so `docker run` locally behaves like the task on Fargate.
FROM golang:1.27 AS build
WORKDIR /src
COPY healthcheck/go.mod healthcheck/main.go ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/healthcheck .

FROM orders:dev
COPY --from=build /out/healthcheck /healthcheck
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 CMD ["/healthcheck"]
