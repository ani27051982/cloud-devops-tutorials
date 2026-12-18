# Make targets for cloud/gcp/03-cloud-functions: tests, the deploy checks and both functions served locally.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check deploy/*.yaml
#   make deploy-commands                         print the gcloud commands (nothing is deployed)
#   make serve                                   create_order on :8080 with functions-framework
#   make serve-events                            on_order_created on :8081 (CloudEvents)
#   make call                                    POST an order to :8080
LESSON := cloud/gcp/03-cloud-functions
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check deploy-commands serve serve-events call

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

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from gcf_lesson import deploy_config; from gcf_lesson.checks import check_function; out = [p for n in ('create-order', 'on-order-created', 'first-draft') for p in check_function(deploy_config(n))]; print('\n'.join(out))"

deploy-commands:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import shlex; from gcf_lesson import deploy_config; from gcf_lesson.checks import gcloud_command; [print(shlex.join(gcloud_command(deploy_config(n))), end='\n\n') for n in ('create-order', 'on-order-created')]"

serve:
	$(PYTHON) -m functions_framework --source function/main.py --target create_order --port 8080

serve-events:
	$(PYTHON) -m functions_framework --source function/main.py --target on_order_created --signature-type cloudevent --port 8081

call:
	curl -sS -X POST http://127.0.0.1:8080/ -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-key-0001' -d '{"customerId": "c-42", "lines": [{"sku": "A-1", "qty": 2, "unitPriceCents": 1250}]}'
