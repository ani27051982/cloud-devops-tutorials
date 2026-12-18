# Lesson 01 targets: the three test levels, plus the plan/apply/show/destroy loop by hand.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# The by-hand targets run terraform in this folder; state and out/ are git-ignored.

LESSON := terraform/01-plan-apply-and-state
ROOT   := ../..
PYTHON ?= python3
TF     ?= terraform

.PHONY: test unit integration regression golden init plan apply show state destroy clean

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

init:
	$(TF) init

plan: init
	$(TF) plan -out=tfplan

apply:
	$(TF) apply tfplan

show:
	$(TF) show -json | $(PYTHON) -m json.tool

state:
	$(TF) state list
	$(TF) state show random_pet.server

destroy:
	$(TF) destroy -auto-approve

clean:
	rm -rf .terraform out tfplan terraform.tfstate terraform.tfstate.backup
