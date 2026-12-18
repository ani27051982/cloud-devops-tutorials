# Targets for the multi-stage-builds lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make images              build the Go, Java and Python orders images (tags cdt-docker/orders-<lang>:02)
#   make single-stage        the Go image without a runtime stage, to compare sizes
#   make sizes               sum of layer sizes for each image
LESSON := docker/02-multi-stage-builds
ROOT := ../..
PYTHON ?= python3
IMAGES := cdt-docker/orders-go:02 cdt-docker/orders-java:02 cdt-docker/orders-python:02 cdt-docker/orders-go:02-single

.PHONY: test unit integration regression golden images single-stage sizes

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
	cd $(ROOT) && for lang in go java python; do \
	  docker build -f $(LESSON)/$$lang/Dockerfile -t cdt-docker/orders-$$lang:02 apps/orders/$$lang || exit 1; done

single-stage:
	cd $(ROOT) && docker build -f $(LESSON)/go/Dockerfile.single-stage -t cdt-docker/orders-go:02-single apps/orders/go

sizes:
	@for img in $(IMAGES); do printf '%-34s ' $$img; \
	  docker history --human=false --format '{{.Size}}' $$img | awk '{s+=$$1} END {printf "%.1f MB\n", s/1e6}'; done
