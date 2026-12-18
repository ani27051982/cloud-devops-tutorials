# Targets for the dependencies-and-library-charts lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make deps                build the file:// dependencies in place, leaves first (git ignores the output)
#   make render              the umbrella with default switches
#   make install | worker-off | uninstall   on kind, namespace h05-demo
LESSON := helm/05-dependencies-and-library-charts
ROOT := ../..
PYTHON ?= python3
NS ?= h05-demo

.PHONY: test unit integration regression golden deps render install worker-off uninstall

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

deps:
	helm dependency build charts/orders-api
	helm dependency build charts/orders-worker
	helm dependency build charts/platform

render: deps
	helm template shop charts/platform -n $(NS)

install: deps
	helm install shop charts/platform -n $(NS) --create-namespace --wait --timeout 5m

worker-off:
	helm upgrade shop charts/platform -n $(NS) --reuse-values --set orders-worker.enabled=false --wait

uninstall:
	helm uninstall shop -n $(NS) --wait
	kubectl delete namespace $(NS) --wait=false
