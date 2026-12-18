# Targets for the actions-anatomy lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make lint          actionlint on the example workflow (in a throwaway repository layout)
#   make version       compute-version.sh for a push to main, a tag and a pull request
LESSON := cicd/01-actions-anatomy
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden lint version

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

version:
	EVENT_NAME=push REF=refs/heads/main SHA=0123456789abcdef scripts/compute-version.sh
	EVENT_NAME=push REF=refs/tags/v1.4.2 SHA=0123456789abcdef scripts/compute-version.sh
	EVENT_NAME=pull_request REF=refs/pull/42/merge SHA=0123456789abcdef scripts/compute-version.sh
