# Targets for the compose-local-stack lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make up | down | ps | logs   the stack (orders + postgres) with env/local.env
#   make polyglot            also start the Java and Python orders services
#   make psql                open psql in a container of its own, on the stack's network
LESSON := docker/06-compose-local-stack
ROOT := ../..
PYTHON ?= python3
COMPOSE := docker compose --env-file env/local.env

.PHONY: test unit integration regression golden up down ps logs polyglot psql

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

up:
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) --profile polyglot --profile tools down

ps:
	$(COMPOSE) ps -a

logs:
	$(COMPOSE) logs -f orders

polyglot:
	$(COMPOSE) --profile polyglot up -d --build --wait

psql:
	$(COMPOSE) --profile tools run --rm psql
