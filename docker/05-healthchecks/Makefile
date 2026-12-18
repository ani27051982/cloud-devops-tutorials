# Targets for the healthchecks lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make image               build the Go orders image with a HEALTHCHECK (tag cdt-docker/orders-health:05)
#   make watch               run it with a 5 s start-up delay and print the health status once a second
LESSON := docker/05-healthchecks
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden image watch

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

image:
	cd $(ROOT) && docker build -f $(LESSON)/Dockerfile --build-context probe-src=$(LESSON)/probe \
	  -t cdt-docker/orders-health:05 apps/orders/go

watch:
	docker run -d --name h05 -p 127.0.0.1:8080:8080 -e STARTUP_DELAY_SECONDS=5 cdt-docker/orders-health:05
	for i in $$(seq 1 15); do docker inspect -f '{{.State.Health.Status}}' h05; sleep 1; done
	docker container rm --force h05
