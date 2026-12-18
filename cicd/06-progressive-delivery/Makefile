# Targets for the progressive-delivery lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make plan              what each canary step does (pods per version, who moves it on)
#   make install-rollouts  Argo Rollouts v1.10.2 on the current cluster (server-side apply)
#   make canary            apply the canary in namespace c06-demo; make update changes GREETING to v2
#   make status            the Rollout's phase, step and pods
#   make promote           pass the manual gate (scripts/promote.sh)
#   make clean             delete namespace c06-demo
LESSON := cicd/06-progressive-delivery
ROOT := ../..
PYTHON ?= python3
NS ?= c06-demo

.PHONY: test unit integration regression golden plan install-rollouts canary update status promote clean

test:
	cd $(ROOT) && $(PYTHON) -m pytest $(LESSON)

unit:
	cd $(ROOT) && $(PYTHON) -m pytest -m unit $(LESSON)

integration:
	cd $(ROOT) && $(PYTHON) -m pytest -m integration $(LESSON)

regression:
	cd $(ROOT) && $(PYTHON) -m pytest -m regression $(LESSON)

golden:
	cd $(ROOT) && UPDATE_GOLDEN=1 $(PYTHON) -m pytest -m regression $(LESSON)

plan:
	$(PYTHON) scripts/canary_plan.py manifests/canary/orders.yaml

install-rollouts:
	kubectl apply --server-side --force-conflicts -k argo-rollouts
	kubectl -n argo-rollouts rollout status deployment/argo-rollouts --timeout=240s

canary:
	kubectl create namespace $(NS) --dry-run=client -o yaml | kubectl apply -f -
	kubectl -n $(NS) apply -f manifests/canary/orders.yaml

update:
	sed 's/value: v1/value: v2/' manifests/canary/orders.yaml | kubectl -n $(NS) apply -f -

status:
	kubectl -n $(NS) get rollout orders-canary -o jsonpath='{.status.phase} step {.status.currentStepIndex}{"\n"}'
	kubectl -n $(NS) get pods -L rollouts-pod-template-hash

promote:
	scripts/promote.sh $(NS) orders-canary

clean:
	kubectl delete namespace $(NS) --wait=false
