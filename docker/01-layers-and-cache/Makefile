# Targets for the layers-and-cache lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make slow | fast         build the orders image with the cache-hostile / cache-friendly Dockerfile
#   make history             docker history of both images
LESSON := docker/01-layers-and-cache
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden slow fast history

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

slow:
	cd $(ROOT) && docker build --progress=plain -f $(LESSON)/Dockerfile.slow -t cdt-docker/orders-python:01-slow apps/orders/python

fast:
	cd $(ROOT) && docker build --progress=plain -f $(LESSON)/Dockerfile.fast -t cdt-docker/orders-python:01-fast apps/orders/python

history:
	docker history cdt-docker/orders-python:01-slow
	docker history cdt-docker/orders-python:01-fast
