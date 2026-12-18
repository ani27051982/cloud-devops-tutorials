# Make targets for cloud/gcp/01-iam-and-service-accounts: tests, the policy checks and the access decisions.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check the policies, service accounts and provider (DRAFT=1 for the first draft)
#   make decide                                  the decision for every scenario in policies/scenarios.json
LESSON := cloud/gcp/01-iam-and-service-accounts
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check decide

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

DRAFT ?=

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) DRAFT=$(DRAFT) $(PYTHON) -c "import os; from gcpiam_lesson import load; from gcpiam_lesson.checks import *; d = bool(os.environ['DRAFT']); out = check_policy(load('policies', 'first-draft' if d else 'orders-prod')) + check_service_accounts(load('policies', 'service-accounts')['first-draft' if d else 'lesson']) + check_provider(load('wif', 'first-draft-provider' if d else 'github-provider')); print('\n'.join(out) or 'no problems')"

decide:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from gcpiam_lesson import load; from gcpiam_lesson.access import decide; p = load('policies', 'orders-prod'); [print(f\"{decide(p, s)['decision']:5}  {s['name']:55}  {decide(p, s)['by']}\") for s in load('policies', 'scenarios')['scenarios']]"
