# Targets for the signals-and-graceful-shutdown lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make images              one image per start-up style (tags cdt-docker/orders-go:04-<variant>)
#   make stop-all            start each, docker stop it with a 3 s grace period, print exit code and time
#   make lint                pid1_check.py over every Dockerfile in docker/
LESSON := docker/04-signals-and-graceful-shutdown
ROOT := ../..
PYTHON ?= python3
VARIANTS := shell-form script-no-exec script-exec tini exec-form

.PHONY: test unit integration regression golden images stop-all lint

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

images:
	cd $(ROOT) && for v in $(VARIANTS); do \
	  docker build --target $$v -f $(LESSON)/Dockerfile -t cdt-docker/orders-go:04-$$v apps/orders/go || exit 1; done

stop-all:
	@for v in $(VARIANTS); do docker run -d --name s04-$$v cdt-docker/orders-go:04-$$v >/dev/null; sleep 2; \
	  s=$$(date +%s); docker stop -t 3 s04-$$v >/dev/null; e=$$(date +%s); \
	  echo "$$v: exit $$(docker inspect -f '{{.State.ExitCode}}' s04-$$v) after about $$((e - s)) s"; \
	  docker container rm s04-$$v >/dev/null; done

lint:
	cd $(ROOT) && $(PYTHON) $(LESSON)/pid1_check.py $$(find docker -name 'Dockerfile*' -not -path '*/tests/*')
