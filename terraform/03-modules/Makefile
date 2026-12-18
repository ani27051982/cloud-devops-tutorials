# Lesson 03 targets: the three test levels, plus apply and the v1 -> v2 module upgrade by hand.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/03-modules
ROOT   := ../..
PYTHON ?= python3
TF     ?= terraform

test:
	cd $(ROOT) && $(PYTHON) -m pytest $(LESSON)

unit:
	cd $(ROOT) && $(PYTHON) -m pytest -m unit $(LESSON)

integration:
	cd $(ROOT) && $(PYTHON) -m pytest -m integration $(LESSON)

regression:
	cd $(ROOT) && $(PYTHON) -m pytest -m regression $(LESSON)

# Rewrite tests/regression/golden after a deliberate change, then review the diff.
golden:
	cd $(ROOT) && UPDATE_GOLDEN=1 $(PYTHON) -m pytest -m regression $(LESSON)

.PHONY: test unit integration regression golden init apply tree destroy clean

init:
	$(TF) init

apply: init
	$(TF) apply -auto-approve

# Every file the three module instances wrote, and their state addresses.
tree:
	find out -type f | sort
	$(TF) state list

destroy:
	$(TF) destroy -auto-approve

clean:
	rm -rf .terraform out tfplan terraform.tfstate terraform.tfstate.backup upgrade_override.tf
