# Lesson 02 targets: the three test levels, plus the index-shift demo by hand.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/02-variables-outputs-and-for-each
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

TOKEN ?= local-demo-token-0123456789

.PHONY: test unit integration regression golden init apply shift-plan destroy clean

init:
	$(TF) init

# Three users, no container (set enable_container=true once orders:dev is built).
apply: init
	$(TF) apply -auto-approve -var api_token=$(TOKEN) -var enable_container=false

# Remove "bob": count replaces [1] and destroys [2]; for_each destroys only ["bob"].
shift-plan:
	$(TF) plan -var api_token=$(TOKEN) -var enable_container=false -var 'users=["alice","carol"]'

destroy:
	$(TF) destroy -auto-approve -var api_token=$(TOKEN) -var enable_container=false

clean:
	rm -rf .terraform out tfplan terraform.tfstate terraform.tfstate.backup
