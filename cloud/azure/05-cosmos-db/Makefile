# Make targets for cloud/azure/05-cosmos-db: tests, the partition key report and the Cosmos DB emulator.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make keys                                   compare partition key candidates on the synthetic workload
#   make budget                                  the RU/s budget and its monthly cost
#   make cosmos-up | cosmos-down                 the Cosmos DB emulator (vnext) on :8081
LESSON := cloud/azure/05-cosmos-db
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram keys budget cosmos-up cosmos-down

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

keys:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from cosmos_lesson.partitioning import analyse, problems, verdict, workload; r=analyse(workload()); [print(k, v, problems(v)) for k, v in r.items()]; print('choose:', verdict(r))"

budget:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import json; from cosmos_lesson import ru; print(json.dumps(ru.budget(ru.ORDERS_PEAK), indent=2))"

cosmos-up:
	docker run -d --name cdt-cosmos -p 8081:8081 -e PROTOCOL=http -e ENABLE_TELEMETRY=false mcr.microsoft.com/cosmosdb/linux/azure-cosmos-emulator:vnext-EN20261123
	@echo "export COSMOS_ENDPOINT=http://127.0.0.1:8081"

cosmos-down:
	docker rm -f cdt-cosmos
