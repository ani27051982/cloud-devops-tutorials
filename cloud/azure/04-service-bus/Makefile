# Make targets for cloud/azure/04-service-bus: tests and the opt-in Service Bus emulator.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make config                                 regenerate emulator/Config.json from sbus_lesson/topology.py
#   make servicebus-up | servicebus-down         the emulator and SQL Server; you must set ACCEPT_EULA=Y yourself
LESSON := cloud/azure/04-service-bus
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram config servicebus-up servicebus-down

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

config:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import json; from sbus_lesson.topology import emulator_config; print(json.dumps(emulator_config(), indent=2))" > $(LESSON)/emulator/Config.json

servicebus-up:
	docker compose -f emulator/docker-compose.yaml up -d
	@for i in $$(seq 1 60); do curl -fsS http://127.0.0.1:5300/health >/dev/null 2>&1 && break; sleep 3; done
	@echo 'export SERVICEBUS_CONNECTION_STRING="Endpoint=sb://localhost;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;"'

servicebus-down:
	ACCEPT_EULA=$${ACCEPT_EULA:-unset} docker compose -f emulator/docker-compose.yaml down
