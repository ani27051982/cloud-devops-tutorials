# Targets for the templates-and-helpers lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make render-dev | render-prod       helm template with an example values file
#   make install | scale | reconfigure  watch a scale keep the pods and a config change roll them
LESSON := helm/02-templates-and-helpers
ROOT := ../..
PYTHON ?= python3
NS ?= h02-demo
CHART := chart/orders

.PHONY: test unit integration regression golden render-dev render-prod install scale reconfigure pods uninstall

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

render-dev:
	helm template shop $(CHART) -n $(NS) -f examples/values-dev.yaml

render-prod:
	helm template shop $(CHART) -n $(NS) -f examples/values-prod.yaml

install:
	helm install shop $(CHART) -n $(NS) --create-namespace --wait --timeout 5m

scale:
	helm upgrade shop $(CHART) -n $(NS) --reuse-values --set replicaCount=3 --wait

reconfigure:
	helm upgrade shop $(CHART) -n $(NS) --reuse-values --set config.greeting=bonjour --wait

pods:
	kubectl get pods -n $(NS) -l app.kubernetes.io/instance=shop -L pod-template-hash

uninstall:
	helm uninstall shop -n $(NS) --wait
	kubectl delete namespace $(NS) --wait=false
