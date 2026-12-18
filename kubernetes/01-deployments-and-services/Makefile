# Make targets for kubernetes/01-deployments-and-services: Deployment, Service, scaling and rollout history
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/01-deployments-and-services
ROOT := ../..
PYTHON ?= python3
NS ?= orders-01

.PHONY: test unit integration regression golden render ns clean deploy port-forward scale history undo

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

port-forward:
	kubectl port-forward -n $(NS) svc/orders 8080:80

scale:
	kubectl scale -n $(NS) deployment/orders --replicas=3
	kubectl get endpointslices -n $(NS) -l kubernetes.io/service-name=orders

history:
	kubectl rollout history -n $(NS) deployment/orders

undo:
	kubectl rollout undo -n $(NS) deployment/orders
