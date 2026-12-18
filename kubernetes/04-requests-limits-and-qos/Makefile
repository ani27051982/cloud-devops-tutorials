# Make targets for kubernetes/04-requests-limits-and-qos: QoS classes, CPU throttling and OOMKill
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/04-requests-limits-and-qos
ROOT := ../..
PYTHON ?= python3
NS ?= orders-04

.PHONY: test unit integration regression golden render ns clean deploy qos burn oom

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
	for d in guaranteed burstable besteffort; do kubectl rollout status -n $(NS) deployment/orders-$$d --timeout=180s; done

qos:
	kubectl get pods -n $(NS) -o custom-columns=NAME:.metadata.name,QOS:.status.qosClass

# 30 s of four /burn loops against the guaranteed pod, then its CFS counters from cAdvisor.
burn:
	kubectl delete pod -n $(NS) burn --ignore-not-found
	kubectl run burn -n $(NS) --restart=Never --image=curlimages/curl:8.11.1 --command -- sh -c \
	  'end=$$(( $$(date +%s) + 30 )); for i in 1 2 3 4; do (while [ $$(date +%s) -lt $$end ]; do curl -s -o /dev/null "http://orders-guaranteed/burn?ms=200"; done) & done; wait'
	kubectl wait -n $(NS) pod/burn --for=jsonpath='{.status.phase}'=Succeeded --timeout=120s
	NODE=$$(kubectl get pods -n $(NS) -l app.kubernetes.io/name=orders-guaranteed -o jsonpath='{.items[0].spec.nodeName}'); \
	kubectl get --raw /api/v1/nodes/$$NODE/proxy/metrics/cadvisor | grep 'container_cpu_cfs' | grep 'namespace="$(NS)"' | grep orders-guaranteed

oom: ns
	kubectl apply -n $(NS) -k oom
	kubectl wait -n $(NS) pod/memory-hog --for=jsonpath='{.status.phase}'=Failed --timeout=180s
	kubectl get pod -n $(NS) memory-hog -o jsonpath='{.status.containerStatuses[0].state.terminated}'; echo
