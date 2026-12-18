#!/usr/bin/env bash
# Promotes a paused Argo Rollout with two kubectl patches, the same ones `kubectl argo rollouts promote` sends.
# Used by the lesson's integration test and Makefile; the plugin is not needed.
# Author: Animesh Kumar Dubey
#
#   promote.sh <namespace> <rollout>
#
# Paused with pause conditions (a canary pause step, or a blue/green waiting for promotion):
#   clear status.pauseConditions; the controller then completes the step itself.
# Not paused but mid-way through canary steps: move status.currentStepIndex one step on.
# spec.paused (a person paused the Rollout): set it back to false.
set -euo pipefail

ns="${1:?usage: promote.sh <namespace> <rollout>}"
name="${2:?usage: promote.sh <namespace> <rollout>}"
get() { kubectl -n "$ns" get rollout "$name" -o "jsonpath=$1"; }

if [ "$(get '{.spec.paused}')" = "true" ]; then
  kubectl -n "$ns" patch rollout "$name" --type=merge -p '{"spec":{"paused":false}}'
fi

if [ -n "$(get '{.status.pauseConditions}')" ]; then
  kubectl -n "$ns" patch rollout "$name" --subresource=status --type=merge -p '{"status":{"pauseConditions":null}}'
  echo "promote: cleared the pause conditions of $ns/$name"
elif [ -n "$(get '{.spec.strategy.canary}')" ]; then
  index="$(get '{.status.currentStepIndex}')"
  steps="$(kubectl -n "$ns" get rollout "$name" -o json | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["spec"]["strategy"]["canary"].get("steps") or []))')"
  if [ "${index:-0}" -lt "$steps" ]; then
    kubectl -n "$ns" patch rollout "$name" --subresource=status --type=merge -p "{\"status\":{\"currentStepIndex\":$((${index:-0} + 1))}}"
    echo "promote: moved $ns/$name to step $((${index:-0} + 1)) of $steps"
  else
    echo "promote: $ns/$name has no step left to skip"
  fi
else
  echo "promote: $ns/$name is not paused"
fi
