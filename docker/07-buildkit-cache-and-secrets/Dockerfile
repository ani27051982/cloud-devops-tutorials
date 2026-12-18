# BuildKit mounts for the Python orders image: pip's cache between builds, a secret that never lands in a layer.
# Author: Animesh Kumar Dubey
#
#   printf '%s' "$INDEX_TOKEN" > /tmp/index_token
#   docker build -f docker/07-buildkit-cache-and-secrets/Dockerfile \
#     --secret id=index_token,src=/tmp/index_token -t cdt-docker/orders-python:07 apps/orders/python
FROM python:3.13.18-slim-trixie AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements.txt .
# secret: /run/secrets/index_token and $INDEX_TOKEN exist for this RUN only; nothing is written to the layer.
#   With a private index you would add:  --extra-index-url "https://__token__:${INDEX_TOKEN}@pkgs.example.com/simple"
# cache: pip's download cache survives between builds in BuildKit, but is never part of the image.
RUN --mount=type=secret,id=index_token,env=INDEX_TOKEN,required=true \
    --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    echo "index token present: ${#INDEX_TOKEN} bytes" \
 && /opt/venv/bin/pip install --no-compile -r requirements.txt

FROM python:3.13.18-slim-trixie AS runtime
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY orders/ ./orders/
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65532:65532
ENTRYPOINT ["python", "-m", "orders"]
