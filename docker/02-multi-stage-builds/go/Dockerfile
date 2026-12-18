# Multi-stage build of the Go orders service: a 1.3 GB toolchain stage, a distroless runtime stage.
# Author: Animesh Kumar Dubey
#
# Build from the repository root:
#   docker build -f docker/02-multi-stage-builds/go/Dockerfile -t cdt-docker/orders-go:02 apps/orders/go

# ---- stage 1: compile a static binary --------------------------------------------------------
FROM golang:1.27 AS build
WORKDIR /src
# Dependencies first: this layer is reused until go.mod or go.sum change.
COPY go.mod go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY *.go ./
# CGO off: no libc dependency, so the binary runs on an image without one.
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/orders .

# ---- stage 2: only the binary ----------------------------------------------------------------
# distroless/static: CA certificates, tzdata, /etc/passwd with nonroot (65532). No shell, no libc.
FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=build /out/orders /orders
ARG VERSION=dev
ENV APP_VERSION=${VERSION}
EXPOSE 8080
USER 65532:65532
ENTRYPOINT ["/orders"]
