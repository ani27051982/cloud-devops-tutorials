# Targets for the reusable-workflows-and-composite-actions lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make lint          actionlint (callee, caller and composite action together) and the repository rules
#   make contract      check caller.yml against the reusable workflow's inputs, secrets and outputs
#   make coverage      go test with a cover profile on the orders service, then the coverage gate at 50%
LESSON := cicd/03-reusable-workflows-and-composite-actions
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden lint contract coverage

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

contract:
	$(PYTHON) scripts/contract.py workflows/caller.yml workflows/reusable-go-ci.yml

coverage:
	cd $(ROOT)/apps/orders/go && go test -covermode=atomic -coverprofile=/tmp/orders-coverage.out ./...
	$(PYTHON) scripts/coverage_gate.py /tmp/orders-coverage.out --threshold 50
