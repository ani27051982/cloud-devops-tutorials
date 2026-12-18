# Make targets for kubernetes/02-configmaps-and-secrets: generated immutable ConfigMaps and Secrets
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/02-configmaps-and-secrets
ROOT := ../..
PYTHON ?= python3
NS ?= orders-02

.PHONY: test unit integration regression golden render ns clean deploy greeting change reader-logs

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

greeting:
	kubectl port-forward -n $(NS) svc/orders 18080:80 >/dev/null & PF=$$!; sleep 2; \
	curl -s localhost:18080/version; echo; kill $$PF

# Change GREETING in a temporary copy (the repository stays as it is) and apply it.
change:
	rm -rf /tmp/orders-02 && cp -r k8s /tmp/orders-02
	sed -i 's/^GREETING=.*/GREETING=hola/' /tmp/orders-02/config/orders.env
	kubectl apply -n $(NS) -k /tmp/orders-02
	kubectl rollout status -n $(NS) deployment/orders --timeout=180s
	kubectl get configmaps -n $(NS)

reader-logs:
	kubectl logs -n $(NS) deployment/orders -c config-reader --tail=4
