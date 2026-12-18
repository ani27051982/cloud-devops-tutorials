# Targets for the buildkit-cache-and-secrets lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make image               build with a secret (TOKEN=..., a dummy by default) and the pip cache mount
#   make leaky               the wrong way, then scan the saved image for the token
#   make multiarch           linux/amd64 + linux/arm64 into orders-multiarch.tar (OCI layout, under /tmp)
LESSON := docker/07-buildkit-cache-and-secrets
ROOT := ../..
PYTHON ?= python3
TOKEN ?= dummy-token-for-the-demo
OUT_DIR ?= /tmp/cdt-docker-07

.PHONY: test unit integration regression golden image leaky multiarch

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

# The token goes to a file outside the repository; BuildKit reads it only for the one RUN that mounts it.
image:
	@mkdir -p $(OUT_DIR); umask 077; printf '%s' '$(TOKEN)' > $(OUT_DIR)/index_token
	cd $(ROOT) && docker build --progress=plain --secret id=index_token,src=$(OUT_DIR)/index_token \
	  -f $(LESSON)/Dockerfile -t cdt-docker/orders-python:07 apps/orders/python

leaky:
	@mkdir -p $(OUT_DIR)
	docker build -f Dockerfile.leaky --build-arg INDEX_TOKEN=$(TOKEN) -t cdt-docker/leaky:07 .
	docker save -o $(OUT_DIR)/leaky.tar cdt-docker/leaky:07
	-$(PYTHON) scan_image.py $(OUT_DIR)/leaky.tar '$(TOKEN)'

multiarch:
	@mkdir -p $(OUT_DIR)
	cd $(ROOT) && docker buildx build --platform linux/amd64,linux/arm64 -f $(LESSON)/Dockerfile.multiarch \
	  --output type=oci,dest=$(OUT_DIR)/orders-multiarch.tar apps/orders/go
	@echo "OCI layout written to $(OUT_DIR)/orders-multiarch.tar"
