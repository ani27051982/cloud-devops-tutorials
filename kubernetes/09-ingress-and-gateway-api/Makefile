# Make targets for kubernetes/09-ingress-and-gateway-api: Ingress through ingress-nginx and Gateway API objects
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/09-ingress-and-gateway-api
ROOT := ../..
PYTHON ?= python3
NS ?= orders-09

.PHONY: test unit integration regression golden render ns clean ingress-nginx gateway-api deploy curl gateway clean-gateway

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
	kustomize build k8s && kustomize build gateway

ns:
	kubectl create namespace $(NS) --dry-run=client -o yaml | kubectl apply -f -

clean:
	kubectl delete namespace $(NS) --ignore-not-found

ingress-nginx:
	kustomize build addons/ingress-nginx | kubectl apply -f -
	kubectl rollout status -n ingress-nginx deployment/ingress-nginx-controller --timeout=300s

gateway-api:
	kustomize build addons/gateway-api | kubectl apply --server-side -f -
# asked again, because kubectl wait fails at once while the CRD has no conditions yet
	@for i in $$(seq 30); do kubectl wait --for=condition=Established crd/httproutes.gateway.networking.k8s.io --timeout=120s && exit 0; sleep 1; done; exit 1

deploy: ns
	kubectl apply -n $(NS) -k k8s
	kubectl rollout status -n $(NS) deployment/orders-v1 --timeout=180s
	kubectl rollout status -n $(NS) deployment/orders-v2 --timeout=180s

curl:
	curl -s -H 'Host: v1.orders.test' localhost:8080/version; echo
	curl -s -H 'Host: v2.orders.test' localhost:8080/version; echo
	curl -s -H 'Host: orders.test' localhost:8080/version; echo
	curl -s -H 'Host: orders.test' localhost:8080/v2/version; echo

gateway: ns
	kubectl apply -n $(NS) -k gateway
	kubectl get gatewayclass cdt-lesson-09
	kubectl get gateway,httproute -n $(NS)

clean-gateway:
	kubectl delete gatewayclass cdt-lesson-09 --ignore-not-found
