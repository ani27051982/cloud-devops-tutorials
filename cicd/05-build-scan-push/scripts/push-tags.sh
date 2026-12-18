#!/usr/bin/env bash
# Tags one local image with every name in $TAGS (one per line) and pushes each; prints the pushed digest.
# Called by workflows/build-scan-push.yml (job push) with the tags from docker/metadata-action.
# Author: Animesh Kumar Dubey
#
#   TAGS=$'registry/orders:main\nregistry/orders:sha-0123456' push-tags.sh orders:ci
set -euo pipefail

source_image="${1:?usage: push-tags.sh <local image>}"
: "${TAGS:?TAGS must list the image names, one per line}"

pushed=0
while IFS= read -r tag; do
  [ -z "$tag" ] && continue
  docker tag "$source_image" "$tag"
  digest="$(docker push "$tag" | sed -n 's/.*digest: \(sha256:[0-9a-f]*\).*/\1/p')"
  echo "pushed $tag $digest"
  pushed=$((pushed + 1))
done <<<"$TAGS"

if [ "$pushed" -eq 0 ]; then
  echo "push-tags: TAGS had no image names" >&2
  exit 1
fi
