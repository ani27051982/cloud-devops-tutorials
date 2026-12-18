# Make targets for kubernetes/06-pdb-and-topology-spread: topology spread and a PodDisruptionBudget
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/06-pdb-and-topology-spread
ROOT := ../..
PYTHON ?= python3
NS ?= orders-06

.PHONY: test unit integration regression golden render ns clean deploy zones drain uncordon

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

SELECTOR := app.kubernetes.io/name=orders,app.kubernetes.io/instance=pdb-demo
ZONE_A_NODE = $$(kubectl get nodes -l topology.kubernetes.io/zone=zone-a -o jsonpath='{.items[0].metadata.name}')

deploy: ns
	kubectl apply -n $(NS) -k k8s
	kubectl rollout status -n $(NS) deployment/orders --timeout=180s

zones:
	kubectl get pods -n $(NS) -l '$(SELECTOR)' -o wide
	kubectl get nodes -L topology.kubernetes.io/zone
	kubectl get pdb -n $(NS)

# Expected to fail after 45 s: the PDB refuses the second eviction. Run `make uncordon` afterwards.
drain:
	-kubectl drain $(ZONE_A_NODE) --ignore-daemonsets --delete-emptydir-data --pod-selector='$(SELECTOR)' --timeout=45s
	kubectl get pods -n $(NS) -l '$(SELECTOR)' -o wide

uncordon:
	kubectl uncordon $(ZONE_A_NODE)
