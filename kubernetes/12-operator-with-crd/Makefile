# Make targets for kubernetes/12-operator-with-crd: an OrderService CRD and its Go operator
# Author: Animesh Kumar Dubey
#
# The test targets run pytest from the repository root, so the root conftest.py
# (markers by folder) and tools/testkit.py apply. The other targets drive the
# kind cluster "cdt" (`make cluster orders-image` from the repository root).
LESSON := kubernetes/12-operator-with-crd
ROOT := ../..
PYTHON ?= python3
NS ?= orders-12

.PHONY: test unit integration regression golden render ns clean go-test image install deploy status scale drift logs uninstall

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
	kustomize build config/crd && kustomize build config/operator && kustomize build config/samples

ns:
	kubectl create namespace $(NS) --dry-run=client -o yaml | kubectl apply -f -

clean:
	kubectl delete namespace $(NS) --ignore-not-found

KIND_CLUSTER ?= cdt

go-test:
	cd operator && go vet ./... && go test ./...

image:
	docker build -t orders-operator:dev operator
	kind load docker-image orders-operator:dev --name $(KIND_CLUSTER)

install: image
	kubectl apply -k config/crd
# asked again, because kubectl wait fails at once while the CRD has no conditions yet
	@for i in $$(seq 30); do kubectl wait --for=condition=Established crd/orderservices.cdt.example.com --timeout=120s && exit 0; sleep 1; done; exit 1
	kubectl apply -k config/operator
	kubectl rollout status -n orders-operator deployment/orders-operator --timeout=180s

deploy: ns
	kubectl apply -n $(NS) -k config/samples
	kubectl get orderservice,deployment,service -n $(NS)

status:
	kubectl get orderservice -n $(NS)
	kubectl get orderservice orders -n $(NS) -o jsonpath='{.status}'; echo

scale:
	kubectl scale orderservice/orders -n $(NS) --replicas=3
	kubectl get deployment orders -n $(NS)

# Scale the Deployment by hand and watch the operator put it back.
drift:
	kubectl scale deployment/orders -n $(NS) --replicas=5
	sleep 5
	kubectl get deployment orders -n $(NS)

logs:
	kubectl logs -n orders-operator deployment/orders-operator --tail=50

uninstall:
	kubectl delete -k config/operator --ignore-not-found
	kubectl delete -k config/crd --ignore-not-found
