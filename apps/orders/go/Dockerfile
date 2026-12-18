# syntax=docker/dockerfile:1
# The image every Kubernetes, Helm and CI/CD lesson deploys (tag: orders:dev).
# Author: Animesh Kumar Dubey
#
# Stage 1 compiles a static binary with the module cache kept between builds;
# stage 2 is distroless/static: no shell, no package manager, runs as nonroot (65532).
# The docker/ lessons explain each line; this file is the finished result.
FROM golang:1.27 AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY *.go ./
ARG VERSION=dev
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/orders .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=builder /out/orders /orders
ARG VERSION=dev
ENV APP_VERSION=${VERSION}
EXPOSE 8080
# Numeric, so Kubernetes runAsNonRoot can verify it (65532 is distroless "nonroot").
USER 65532:65532
ENTRYPOINT ["/orders"]
