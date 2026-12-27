# The Python orders image, hardened: a named non-root user, no setuid binaries, code the app cannot change.
# Author: Animesh Kumar Dubey
#
#   docker build -f docker/03-minimal-nonroot-images/python/Dockerfile -t cdt-docker/orders-python:03 apps/orders/python
FROM python:3.13.18-slim-trixie AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
COPY requirements.txt .
RUN /opt/venv/bin/pip install --no-compile -r requirements.txt

FROM python:3.13.18-slim-trixie AS runtime
# 1. A fixed UID/GID (10001, higher than the first users of a host), no home, no login shell.
# 2. No setuid/setgid programs: su, passwd, mount and friends cannot raise privileges.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app \
 && find / -xdev -perm /6000 -type f -exec chmod a-s {} +
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# 3. Owned by root, readable by everyone: the app user can run the code but not rewrite it.
COPY orders/ ./orders/
ARG VERSION=dev
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_VERSION=${VERSION}
EXPOSE 8080
USER 10001:10001
ENTRYPOINT ["python", "-m", "orders"]
