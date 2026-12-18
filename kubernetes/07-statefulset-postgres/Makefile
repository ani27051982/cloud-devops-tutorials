# Make targets for kubernetes/07-statefulset-postgres: PostgreSQL StatefulSet with a persistent volume
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/07-statefulset-postgres
ROOT := ../..
PYTHON ?= python3
NS ?= orders-07

.PHONY: test unit integration regression golden render ns clean deploy order orders kill-db psql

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

PF = kubectl port-forward -n $(NS) svc/orders 18080:80 >/dev/null & PF=$$!; sleep 2

deploy: ns
	kubectl apply -n $(NS) -k k8s
	kubectl rollout status -n $(NS) statefulset/postgres --timeout=300s
	kubectl rollout status -n $(NS) deployment/orders --timeout=300s
	kubectl get pvc -n $(NS)

order:
	$(PF); curl -s -X POST localhost:18080/orders -d '{"item":"durable-widget","quantity":3}'; echo; kill $$PF

orders:
	$(PF); curl -s localhost:18080/orders; echo; kill $$PF

kill-db:
	kubectl delete pod -n $(NS) postgres-0
	kubectl wait -n $(NS) pod/postgres-0 --for=condition=Ready --timeout=240s
	kubectl get pvc -n $(NS)

psql:
	kubectl exec -it -n $(NS) postgres-0 -- psql -U orders -d orders -c 'SELECT * FROM orders'
