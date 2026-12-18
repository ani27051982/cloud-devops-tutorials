# Targets for the matrix-and-caching lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make lint          actionlint and the repository rules on the example workflow
#   make expand        the jobs GitHub starts for the workflow's matrix
#   make smoke         build the orders binary and smoke-test it with the in-memory store
LESSON := cicd/02-matrix-and-caching
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden lint expand smoke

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
	$(PYTHON) ../_lib/lint_lesson.py .

expand:
	$(PYTHON) scripts/matrix_expand.py workflows/test-matrix.yml test

smoke:
	cd $(ROOT)/apps/orders/go && go build -o /tmp/orders-smoke .
	scripts/smoke.sh /tmp/orders-smoke memory
