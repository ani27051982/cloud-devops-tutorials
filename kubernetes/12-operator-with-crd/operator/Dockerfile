# syntax=docker/dockerfile:1
# Image of the lesson 12 operator (tag: orders-operator:dev), built and kind-loaded by the integration test.
# Author: Animesh Kumar Dubey
#
# Same shape as apps/orders/go: a static Go binary on distroless/static, run as nonroot.
FROM golang:1.27 AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY main.go ./
COPY api/ api/
COPY internal/ internal/
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/manager .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=builder /out/manager /manager
# Numeric, so Kubernetes runAsNonRoot can verify it (65532 is distroless "nonroot").
USER 65532:65532
ENTRYPOINT ["/manager"]
