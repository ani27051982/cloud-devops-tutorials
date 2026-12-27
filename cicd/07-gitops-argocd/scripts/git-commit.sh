#!/usr/bin/env bash
# Commits a change to the in-cluster Git server's orders.git, the way a merged pull request would, and prints the new commit.
# Used by the GitOps lesson's integration test and Makefile.
# Author: Animesh Kumar Dubey
#
#   git-commit.sh "<shell command run in the checkout>" "<commit message>"
#   git-commit.sh "sed -i 's/replicas: 2/replicas: 3/' apps/orders/deployment.yaml" "orders: 3 replicas"
set -euo pipefail

change="${1:?usage: git-commit.sh <change command> <message>}"
message="${2:?usage: git-commit.sh <change command> <message>}"

# shellcheck disable=SC2016  # expanded inside the pod, not here
kubectl -n c07-git exec deploy/git-server -c git-daemon -- sh -c '
  set -eu
  dir="$(mktemp -d)"
  git clone -q /srv/git/orders.git "$dir"
  cd "$dir"
  sh -c "$1"
  git add -A   # also files the change created; commit -a alone leaves them out
  git -c user.name=gitops-lesson -c user.email=gitops-lesson@example.invalid commit -q -m "$2"
  git push -q origin main
  git rev-parse HEAD
' git-commit "$change" "$message"
