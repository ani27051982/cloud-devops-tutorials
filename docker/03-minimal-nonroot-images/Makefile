# Targets for the minimal-nonroot-images lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make images              build the hardened Python and Java images (tags cdt-docker/orders-<lang>:03)
#   make run-hardened        run the Python image with the flags in hardened.flags on 127.0.0.1:8080
LESSON := docker/03-minimal-nonroot-images
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden images run-hardened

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
	cd $(ROOT) && docker build -f $(LESSON)/python/Dockerfile -t cdt-docker/orders-python:03 apps/orders/python
	cd $(ROOT) && docker build -f $(LESSON)/java/Dockerfile -t cdt-docker/orders-java:03 apps/orders/java

run-hardened:
	docker run --rm -p 127.0.0.1:8080:8080 $$(grep -v '^#' hardened.flags) cdt-docker/orders-python:03
