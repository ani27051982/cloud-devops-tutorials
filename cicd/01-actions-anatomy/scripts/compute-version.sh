#!/usr/bin/env bash
# Computes the build version and whether to publish, from the event that started the workflow.
# Called by workflows/ci.yml (job meta); writes version= and publish= to $GITHUB_OUTPUT.
# Author: Animesh Kumar Dubey
#
#   push of tag v1.2.3        -> version 1.2.3,             publish true
#   push to main              -> version main-<sha7>,       publish true
#   pull_request #42          -> version pr42-<sha7>,       publish false
#   workflow_dispatch on a/b  -> version a-b-<sha7>,        publish = the input (default false)
set -euo pipefail

: "${EVENT_NAME:?EVENT_NAME is required}" "${REF:?REF is required}" "${SHA:?SHA is required}"
short="${SHA:0:7}"
publish=false

case "$EVENT_NAME:$REF" in
  push:refs/tags/v*)
    version="${REF#refs/tags/v}"
    if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
      echo "tag ${REF#refs/tags/} is not SemVer (vMAJOR.MINOR.PATCH)" >&2
      exit 1
    fi
    publish=true
    ;;
  push:refs/heads/main)
    version="main-$short"
    publish=true
    ;;
  pull_request:refs/pull/*)
    number="${REF#refs/pull/}"
    version="pr${number%%/*}-$short"
    ;;
  workflow_dispatch:refs/heads/*|push:refs/heads/*)
    branch="${REF#refs/heads/}"
    # Image tags allow [A-Za-z0-9_.-]; a branch like feature/x becomes feature-x.
    version="$(printf '%s' "$branch" | tr -c 'A-Za-z0-9_.-' '-')-$short"
    [[ "${FORCE_PUBLISH:-false}" == "true" ]] && publish=true
    ;;
  *)
    echo "unsupported event $EVENT_NAME for $REF" >&2
    exit 1
    ;;
esac

echo "version=$version publish=$publish"
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    echo "version=$version"
    echo "publish=$publish"
  } >> "$GITHUB_OUTPUT"
fi
