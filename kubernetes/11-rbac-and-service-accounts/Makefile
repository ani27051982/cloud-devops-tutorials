# Make targets for kubernetes/11-rbac-and-service-accounts: ServiceAccounts, Roles and RoleBindings
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/11-rbac-and-service-accounts
ROOT := ../..
PYTHON ?= python3
NS ?= orders-11

.PHONY: test unit integration regression golden render ns clean deploy can-i as-deployer as-reader check-log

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

SA = system:serviceaccount:$(NS)

# The API server's own answers; "no" exits non-zero, so each line ignores the exit code.
can-i:
	-kubectl auth can-i get configmap/orders-config -n $(NS) --as=$(SA):config-reader
	-kubectl auth can-i get configmap/orders-flags -n $(NS) --as=$(SA):config-reader
	-kubectl auth can-i patch deployments.apps/orders --subresource=scale -n $(NS) --as=$(SA):deployer
	-kubectl auth can-i list secrets -n $(NS) --as=$(SA):deployer
	-kubectl auth can-i create pods --subresource=exec -n $(NS) --as=$(SA):deployer
	kubectl auth can-i --list -n $(NS) --as=$(SA):deployer

as-deployer:
	kubectl scale deployment/orders --replicas=2 -n $(NS) --as=$(SA):deployer
	kubectl rollout status deployment/orders -n $(NS) --as=$(SA):deployer --timeout=180s
	-kubectl delete deployment orders -n $(NS) --as=$(SA):deployer

as-reader:
	kubectl get configmap orders-config -n $(NS) --as=$(SA):config-reader -o jsonpath='{.data.GREETING}'; echo
	-kubectl get configmap orders-flags -n $(NS) --as=$(SA):config-reader

check-log:
	kubectl wait -n $(NS) job/config-check --for=condition=Complete --timeout=180s
	kubectl logs -n $(NS) job/config-check
