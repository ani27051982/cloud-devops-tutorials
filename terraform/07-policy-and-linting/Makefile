# Lesson 07 targets: the test levels, and each linter and policy tool by hand on good/ and bad/.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/07-policy-and-linting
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

CHECKOV  := docker run --rm -v $(CURDIR):/src -w /src bridgecrew/checkov:3.4.15
CONFTEST := docker run --rm -v $(CURDIR):/src -w /src openpolicyagent/conftest:v0.71.1
DIR      ?= bad

.PHONY: test unit integration regression golden tflint checkov policy-verify policy-fixtures plan-json policy-plan clean

# tflint with both rulesets (the aws plugin is downloaded once by --init).
tflint:
	tflint --init --config=$(CURDIR)/.tflint.hcl
	tflint --chdir=$(DIR) --config=$(CURDIR)/.tflint.hcl

checkov:
	$(CHECKOV) --config-file .checkov.yaml -d $(DIR) --framework terraform

# Rego unit tests, then the policies against the hand-written plan fixtures.
policy-verify:
	$(CONFTEST) verify --policy policy

policy-fixtures:
	$(CONFTEST) test --policy policy policy/testdata/good-plan.json policy/testdata/bad-plan.json

# A real plan as JSON (needs registry access), then the policies against it.
plan-json:
	cd $(DIR) && $(TF) init && $(TF) plan -out=tfplan && $(TF) show -json tfplan > ../$(DIR)-plan.json

policy-plan: plan-json
	$(CONFTEST) test --policy policy $(DIR)-plan.json

clean:
	rm -rf good/.terraform bad/.terraform */tfplan *-plan.json
