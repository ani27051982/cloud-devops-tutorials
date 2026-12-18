# Make targets for cloud/azure/01-managed-identity: tests and the role assignment checker.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   the role assignment checker on roles/*.json
LESSON := cloud/azure/01-managed-identity
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check

setup:
	$(PYTHON) -m pip install -r $(ROOT)/requirements-dev.txt -r ../requirements.txt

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

diagram:
	cd $(ROOT) && $(PYTHON) tools/render_diagrams.py --only $(LESSON)

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from msi_lesson import load; from msi_lesson.roles import check; [print(n, check(load(n)) or 'no problems', sep=': ') for n in ('orders-api', 'first-draft')]"
