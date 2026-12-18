# Targets for the OIDC-to-cloud lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | regression | golden
#   make integration   nothing to run: the lesson makes no cloud calls (says so and exits 0)
#   make lint          actionlint and the repository rules on the three deploy workflows
#   make check         the policy checker on the good settings, every fixture token
#   make bad           the policy checker on every bad setting (each one exits 1)
LESSON := cicd/08-oidc-to-cloud
ROOT := ../..
PYTHON ?= python3
CLAIMS := $(sort $(wildcard claims/*.json))
CHECK := $(PYTHON) scripts/oidc_policy.py

.PHONY: test unit integration regression golden lint check bad

test:
	cd $(ROOT) && $(PYTHON) -m pytest $(LESSON)

unit:
	cd $(ROOT) && $(PYTHON) -m pytest -m unit $(LESSON)

integration:
	@echo "no integration tests: this lesson never calls AWS, Azure or GCP"

regression:
	cd $(ROOT) && $(PYTHON) -m pytest -m regression $(LESSON)

golden:
	cd $(ROOT) && UPDATE_GOLDEN=1 $(PYTHON) -m pytest -m regression $(LESSON)

lint:
	$(PYTHON) ../_lib/lint_lesson.py .

check:
	$(CHECK) aws policies/aws/trust-policy.json $(CLAIMS)
	$(CHECK) azure policies/azure/federated-credential.json $(CLAIMS)
	$(CHECK) gcp policies/gcp/provider.yaml --binding policies/gcp/iam-binding.yaml $(CLAIMS)

bad:
	-for f in fixtures/bad-policies/aws/*.json; do echo "== $$f"; $(CHECK) aws $$f $(CLAIMS); done
	-for f in fixtures/bad-policies/azure/*.json; do echo "== $$f"; $(CHECK) azure $$f $(CLAIMS); done
	-for f in no-condition owner-only no-environment; do echo "== $$f"; $(CHECK) gcp fixtures/bad-policies/gcp/$$f.yaml --binding policies/gcp/iam-binding.yaml $(CLAIMS); done
	-echo "== pool-wide-binding"; $(CHECK) gcp policies/gcp/provider.yaml --binding fixtures/bad-policies/gcp/pool-wide-binding.yaml $(CLAIMS)
