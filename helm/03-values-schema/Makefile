# Targets for the values-schema lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make good     lint every cases/good file (must pass)
#   make bad      template every cases/bad file and print the schema errors (each must fail)
LESSON := helm/03-values-schema
ROOT := ../..
PYTHON ?= python3
CHART := chart/orders

.PHONY: test unit integration regression golden good bad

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

good:
	@for f in cases/good/*.yaml; do echo "== $$f"; helm lint --strict $(CHART) -f $$f || exit 1; done

bad:
	@for f in cases/bad/*.yaml; do echo "== $$f"; if helm template x $(CHART) -f $$f >/dev/null; then echo "unexpectedly valid: $$f"; exit 1; fi; done
