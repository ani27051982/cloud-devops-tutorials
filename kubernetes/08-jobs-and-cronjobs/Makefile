# Make targets for kubernetes/08-jobs-and-cronjobs: Jobs, retries and a CronJob
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/08-jobs-and-cronjobs
ROOT := ../..
PYTHON ?= python3
NS ?= orders-08

.PHONY: test unit integration regression golden render ns clean deploy jobs status digest

test: unit regression integration

unit:
	cd $(ROOT) && $(PYTHON) -m pytest -m unit $(LESSON)

regression:
	cd $(ROOT) && $(PYTHON) -m pytest -m regression $(LESSON)

integration:
	cd $(ROOT) && $(PYTHON) -m pytest -m integration $(LESSON)

# Rewrite tests/regression/golden/ after a deliberate change, then review the diff.
golden:
	cd $(ROOT) && UPDATE_GOLDEN=1 $(PYTHON) -m pytest -m regression $(LESSON)

render:
	kustomize build k8s

ns:
	kubectl create namespace $(NS) --dry-run=client -o yaml | kubectl apply -f -

clean:
	kubectl delete namespace $(NS) --ignore-not-found

deploy: ns
	kubectl apply -n $(NS) -k k8s
	kubectl rollout status -n $(NS) deployment/orders --timeout=180s

jobs:
	kubectl apply -n $(NS) -k jobs

status:
	kubectl get jobs -n $(NS) -o custom-columns=NAME:.metadata.name,SUCCEEDED:.status.succeeded,FAILED:.status.failed,CONDITION:.status.conditions[-1].type,REASON:.status.conditions[-1].reason

digest:
	kubectl delete job -n $(NS) digest-now --ignore-not-found
	kubectl create job -n $(NS) --from=cronjob/orders-digest digest-now
	kubectl wait -n $(NS) job/digest-now --for=condition=Complete --timeout=180s
	kubectl logs -n $(NS) job/digest-now
