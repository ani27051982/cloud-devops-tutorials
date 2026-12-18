# Make targets for cloud/aws/03-lambda-and-api-gateway: tests and the API on localhost.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make run                                    the handler behind a local HTTP API on :3000 (in memory)
#   make invoke EVENT=events/apigw-http-get-orders.json   call the handler once with an event
#   make moto-up | moto-down                    a Moto server on :5000 for the integration tests
LESSON := cloud/aws/03-lambda-and-api-gateway
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram run invoke moto-up moto-down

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

EVENT ?= events/apigw-http-get-orders.json

run:
	PYTHONPATH=. $(PYTHON) -m orders_lambda.local_api --port 3000

invoke:
	PYTHONPATH=. $(PYTHON) -c "import json,sys; from orders_lambda.handler import handler; print(json.dumps(handler(json.load(open('$(EVENT)'))), indent=2))"

moto-up:
	docker run -d --name cdt-moto -p 5000:5000 motoserver/moto:5.2.7
	@echo "export MOTO_ENDPOINT=http://127.0.0.1:5000  # the integration tests then reuse it"

moto-down:
	docker rm -f cdt-moto
