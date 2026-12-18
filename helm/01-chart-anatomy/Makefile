# Targets for the chart anatomy lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression     the three test levels (integration needs `make cluster` at the root)
#   make lint | template                            helm lint --strict and helm template with the default values
#   make install | upgrade | broken | rollback      walk the release history by hand on kind
#   make history | uninstall
LESSON := helm/01-chart-anatomy
ROOT := ../..
PYTHON ?= python3
NS ?= h01-demo
CHART := chart/orders

.PHONY: test unit integration regression golden lint template install upgrade broken rollback history uninstall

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

lint:
	helm lint --strict $(CHART)
	helm lint --strict $(CHART) -f values-prod.yaml

template:
	helm template orders $(CHART) --namespace $(NS)

install:
	helm install orders $(CHART) -n $(NS) --create-namespace --wait --timeout 5m

upgrade:
	helm upgrade orders $(CHART) -n $(NS) --set greeting=bonjour --wait --timeout 5m

broken:
	-helm upgrade orders $(CHART) -n $(NS) --set image.tag=does-not-exist --wait --timeout 60s

rollback:
	helm rollback orders 2 -n $(NS) --wait --timeout 5m

history:
	helm history orders -n $(NS)

uninstall:
	helm uninstall orders -n $(NS) --wait
	kubectl delete namespace $(NS) --wait=false
