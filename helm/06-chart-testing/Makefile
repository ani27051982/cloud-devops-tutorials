# Targets for the chart-testing lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make unittest      helm-unittest suites (pinned image, on a copy of the chart)
#   make ct-lint       chart-testing lint (pinned image, from the repository root)
#   make install | helm-test | uninstall   on kind, namespace h06-demo
LESSON := helm/06-chart-testing
ROOT := ../..
PYTHON ?= python3
NS ?= h06-demo
UNITTEST_IMAGE := helmunittest/helm-unittest:4.3.2-1.3.0
CT_IMAGE := quay.io/helmpack/chart-testing:v3.13.0
WORK := $(shell mktemp -d)

.PHONY: test unit integration regression golden unittest ct-lint install helm-test uninstall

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

unittest:
	cp -r charts/orders $(WORK)/
	docker run --rm --user $$(id -u):$$(id -g) -e HOME=/tmp -v $(WORK)/orders:/apps $(UNITTEST_IMAGE) .

ct-lint:
	cd $(ROOT) && docker run --rm -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
	  -v "$$PWD:/repo" -w /repo $(CT_IMAGE) ct lint --config $(LESSON)/ct.yaml

install:
	helm install orders charts/orders -n $(NS) --create-namespace --wait --timeout 5m

helm-test:
	helm test orders -n $(NS) --logs

uninstall:
	helm uninstall orders -n $(NS) --wait
	kubectl delete namespace $(NS) --wait=false
