# Make targets for kubernetes/03-probes-and-zero-downtime-rollouts: probes and a lossless rollout
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/03-probes-and-zero-downtime-rollouts
ROOT := ../..
PYTHON ?= python3
NS ?= orders-03

.PHONY: test unit integration regression golden render ns clean deploy deploy-broken load-rollout clean-broken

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
	kubectl rollout status -n $(NS) deployment/orders --timeout=240s

deploy-broken:
	kubectl create namespace $(NS)-broken --dry-run=client -o yaml | kubectl apply -f -
	kubectl apply -n $(NS)-broken -k broken
	kubectl rollout status -n $(NS)-broken deployment/orders --timeout=240s

# 60 s of load through the Service while every pod is replaced; prints "count status".
load-rollout:
	kubectl delete pod -n $(NS) load --ignore-not-found
	kubectl run load -n $(NS) --restart=Never --image=curlimages/curl:8.11.1 --command -- sh -c \
	  'end=$$(( $$(date +%s) + 60 )); while [ $$(date +%s) -lt $$end ]; do curl -s -o /dev/null -m 2 -w "%{http_code}\n" http://orders/version; sleep 0.05; done'
	kubectl wait -n $(NS) pod/load --for=condition=Ready --timeout=120s
	sleep 5
	kubectl rollout restart -n $(NS) deployment/orders
	kubectl rollout status -n $(NS) deployment/orders --timeout=240s
	kubectl wait -n $(NS) pod/load --for=jsonpath='{.status.phase}'=Succeeded --timeout=180s
	kubectl logs -n $(NS) load | sort | uniq -c

clean-broken:
	kubectl delete namespace $(NS)-broken --ignore-not-found
