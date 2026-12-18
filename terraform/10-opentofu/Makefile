# Lesson 10 targets: the test levels, and the same configuration under Terraform and OpenTofu.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/10-opentofu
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

TOFU ?= tofu
# Example only; real passphrases come from a secret manager.
export TF_VAR_state_passphrase ?= change-me-to-a-long-random-passphrase

.PHONY: test unit integration regression golden tf-apply tofu-apply show-state tofu-fmt

tf-apply:
	mkdir -p .work/terraform && cp *.tf .work/terraform/ && cp encryption.tofu .work/terraform/
	cd .work/terraform && $(TF) init && $(TF) apply

tofu-apply:
	mkdir -p .work/tofu && cp *.tf .work/tofu/ && cp encryption.tofu .work/tofu/
	cd .work/tofu && $(TOFU) init && $(TOFU) apply

# Compare the two state files at rest: plain JSON versus encrypted_data.
show-state:
	head -c 400 .work/terraform/terraform.tfstate; echo
	head -c 400 .work/tofu/terraform.tfstate; echo

tofu-fmt:
	$(TOFU) fmt -check -recursive -diff .
