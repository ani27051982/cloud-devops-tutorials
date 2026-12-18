# Targets for the service-containers lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make lint          actionlint and the repository rules on the example workflow
#   make commands      the docker commands the runner issues for each job's services
#   make db-up         start the on-runner job's PostgreSQL service on this machine (port 5432)
#   make smoke         build the orders binary and run db-smoke.sh against it
#   make db-down       remove the service and its network
LESSON := cicd/04-service-containers
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden lint commands db-up smoke db-down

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

lint:
	$(PYTHON) ../_lib/lint_lesson.py .

commands:
	$(PYTHON) scripts/services_to_docker.py workflows/integration-db.yml on-runner
	$(PYTHON) scripts/services_to_docker.py workflows/integration-db.yml in-container

db-up:
	$(PYTHON) scripts/services_to_docker.py workflows/integration-db.yml on-runner --prefix c04 | grep -v "^#" | sh

smoke:
	cd $(ROOT)/apps/orders/go && go build -o /tmp/orders-db .
	DATABASE_URL=postgres://orders:orders-test-only@localhost:5432/orders?sslmode=disable PG_CONTAINER=c04-postgres scripts/db-smoke.sh /tmp/orders-db

db-down:
	-docker rm -f c04-postgres
	-docker network rm c04-net
