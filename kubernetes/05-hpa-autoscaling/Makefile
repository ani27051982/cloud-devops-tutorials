# Make targets for kubernetes/05-hpa-autoscaling: metrics-server and an HPA on CPU
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/05-hpa-autoscaling
ROOT := ../..
PYTHON ?= python3
NS ?= orders-05

.PHONY: test unit integration regression golden render ns clean metrics-server deploy load unload watch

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

metrics-server:
	kustomize build addons/metrics-server | kubectl apply -f -
	kubectl rollout status -n kube-system deployment/metrics-server --timeout=240s
	until kubectl top nodes >/dev/null 2>&1; do echo "waiting for the first scrape"; sleep 10; done
	kubectl top nodes

deploy: ns
	kubectl apply -n $(NS) -k k8s
	kubectl rollout status -n $(NS) deployment/orders --timeout=180s

load:
	kubectl apply -n $(NS) -k load

unload:
	kubectl delete -n $(NS) -k load --ignore-not-found
	kubectl get hpa -n $(NS) orders -w

watch:
	kubectl get hpa -n $(NS) orders -w
