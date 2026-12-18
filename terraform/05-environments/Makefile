# Lesson 05 targets: the test levels, and both layouts (folder per environment, workspaces) by hand.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/05-environments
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

ENV ?= dev

.PHONY: test unit integration regression golden folder-apply folder-destroy ws-apply ws-destroy clean

# Folder per environment: cd into the environment, plan, apply. Its state is its own.
folder-apply:
	cd dir-per-env/envs/$(ENV) && $(TF) init && $(TF) apply -auto-approve

folder-destroy:
	cd dir-per-env/envs/$(ENV) && $(TF) destroy -auto-approve

# Workspaces: one folder, select the workspace, pass the matching tfvars (the guard checks it).
ws-apply:
	cd workspaces && $(TF) init && ($(TF) workspace select $(ENV) || $(TF) workspace new $(ENV)) && \
	  $(TF) apply -auto-approve -var-file=env/$(ENV).tfvars

ws-destroy:
	cd workspaces && $(TF) workspace select $(ENV) && $(TF) destroy -auto-approve -var-file=env/$(ENV).tfvars

clean:
	rm -rf dir-per-env/envs/*/.terraform dir-per-env/envs/*/out dir-per-env/envs/*/terraform.tfstate* \
	  workspaces/.terraform workspaces/out workspaces/terraform.tfstate*
