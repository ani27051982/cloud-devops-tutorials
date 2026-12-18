# Repository-wide targets. Each lesson also has its own Makefile.
# Author: Animesh Kumar Dubey
#
#   make setup                      Python packages for the tests and the diagrams
#   make test SECTION=docker        every test of one section (default: all sections)
#   make unit | regression          only the fast, offline levels
#   make cluster | cluster-delete   the kind cluster the Kubernetes lessons use
#   make orders-image               build orders:dev and load it into kind
#   make diagrams | diagrams-check  render or validate every docs/architecture.yaml

SECTION ?= .
PYTHON ?= python3
KIND_CLUSTER ?= cdt
export KIND_CLUSTER

.PHONY: setup test unit integration regression cluster cluster-delete orders-image diagrams diagrams-check

setup:
	$(PYTHON) -m pip install -r requirements-dev.txt

test:
	$(PYTHON) -m pytest $(SECTION)

unit:
	$(PYTHON) -m pytest -m unit $(SECTION)

integration:
	$(PYTHON) -m pytest -m integration $(SECTION)

regression:
	$(PYTHON) -m pytest -m regression $(SECTION)

cluster:
	kind create cluster --name $(KIND_CLUSTER) --config tools/kind/cluster.yaml --wait 180s

cluster-delete:
	kind delete cluster --name $(KIND_CLUSTER)

orders-image:
	docker build -t orders:dev apps/orders/go
	kind load docker-image orders:dev --name $(KIND_CLUSTER)

diagrams:
	$(PYTHON) tools/render_diagrams.py

diagrams-check:
	$(PYTHON) tools/render_diagrams.py --check
