# Make targets for kubernetes/10-network-policies: default deny and one allowed client
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/10-network-policies
ROOT := ../..
PYTHON ?= python3
NS ?= orders-10

.PHONY: test unit integration regression golden render ns clean deploy policies probe-client probe-stranger probe-foreign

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

policies:
	kubectl get networkpolicy -n $(NS)

# Each probe prints the HTTP code and curl's exit code: "200 0" reached, "000 28" dropped.
probe-client:
	kubectl run probe-client -n $(NS) --rm -i --restart=Never --image=curlimages/curl:8.11.1 \
	  --labels=orders-client=true --command -- sh -c 'code=$$(curl -s -o /dev/null -m 3 -w "%{http_code}" http://orders/version); echo "$$code $$?"'

probe-stranger:
	kubectl run probe-stranger -n $(NS) --rm -i --restart=Never --image=curlimages/curl:8.11.1 \
	  --command -- sh -c 'code=$$(curl -s -o /dev/null -m 3 -w "%{http_code}" http://orders/version); echo "$$code $$?"'

probe-foreign:
	kubectl run probe-foreign -n default --rm -i --restart=Never --image=curlimages/curl:8.11.1 \
	  --labels=orders-client=true --command -- sh -c 'code=$$(curl -s -o /dev/null -m 3 -w "%{http_code}" http://orders.$(NS).svc.cluster.local/version); echo "$$code $$?"'
