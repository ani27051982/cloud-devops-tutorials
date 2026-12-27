# Targets for the tags-digests-and-registries lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make registry | registry-down   a local registry:3 on localhost:5000 with deletes off
#   make release V=1.0.0     build, push :V, and move :stable to it
#   make pin                 print localhost:5000/orders:stable@sha256:...
#   make check               list image references in docker/ that are pinned by tag only
LESSON := docker/08-tags-digests-and-registries
ROOT := ../..
PYTHON ?= python3
REGISTRY ?= localhost:5000
V ?= 1.0.0

.PHONY: test unit integration regression golden registry registry-down release pin check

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

registry:
	docker run -d --name cdt-registry -p 127.0.0.1:5000:5000 -e REGISTRY_STORAGE_DELETE_ENABLED=false registry:3.1.4

registry-down:
	docker container rm --force --volumes cdt-registry

release:
	cd $(ROOT) && docker build -f $(LESSON)/Dockerfile.pinned --build-arg VERSION=$(V) -t $(REGISTRY)/orders:$(V) apps/orders/go
	docker push $(REGISTRY)/orders:$(V)
	docker tag $(REGISTRY)/orders:$(V) $(REGISTRY)/orders:stable
	docker push $(REGISTRY)/orders:stable

pin:
	$(PYTHON) pin.py pin $(REGISTRY)/orders:stable

check:
	-$(PYTHON) pin.py check ..
