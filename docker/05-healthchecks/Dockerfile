# The Go orders image with a Docker HEALTHCHECK: a tiny static probe binary, because distroless has no curl.
# Author: Animesh Kumar Dubey
#
# The probe's source is a second, named build context (it lives in this lesson, the app in apps/):
#   docker build -f docker/05-healthchecks/Dockerfile \
#     --build-context probe-src=docker/05-healthchecks/probe -t cdt-docker/orders-health:05 apps/orders/go
FROM golang:1.27 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY *.go ./
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/orders .

FROM golang:1.27 AS probe
WORKDIR /probe
COPY --from=probe-src . .
RUN --mount=type=cache,target=/root/.cache/go-build CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/probe .

FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=build /out/orders /orders
COPY --from=probe /out/probe /probe
USER 65532:65532
EXPOSE 8080
# Every 5 s ask readiness; 3 failures in a row = unhealthy. During the first 30 s failures do not count
# and the check runs every second, so a slow start is neither unhealthy nor detected late.
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --start-interval=1s --retries=3 \
  CMD ["/probe", "/healthz/ready"]
ENTRYPOINT ["/orders"]
