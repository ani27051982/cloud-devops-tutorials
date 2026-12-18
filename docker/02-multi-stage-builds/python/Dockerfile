# Multi-stage build of the Python orders service: build a virtualenv, copy only the venv into slim.
# Author: Animesh Kumar Dubey
#
# Build from the repository root:
#   docker build -f docker/02-multi-stage-builds/python/Dockerfile -t cdt-docker/orders-python:02 apps/orders/python

# ---- stage 1: install the dependencies into /opt/venv -----------------------------------------
FROM python:3.13.18-slim-trixie AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
COPY requirements.txt .
# --require-hashes is the next step up; exact pins are the minimum.
RUN /opt/venv/bin/pip install --no-compile -r requirements.txt

# ---- stage 2: the same base, the venv and the code; no pip cache, no build files --------------
# Same base image as stage 1, so the venv's python symlink (/usr/local/bin/python3.13) resolves.
FROM python:3.13.18-slim-trixie AS runtime
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY orders/ ./orders/
ARG VERSION=dev
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_VERSION=${VERSION}
EXPOSE 8080
USER 65532:65532
ENTRYPOINT ["python", "-m", "orders"]
