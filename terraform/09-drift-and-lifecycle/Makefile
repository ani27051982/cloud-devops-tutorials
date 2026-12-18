# Lesson 09 targets: the test levels, and a by-hand tour of drift and each lifecycle rule.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/09-drift-and-lifecycle
ROOT   := ../..
PYTHON ?= python3
TF     ?= terraform

test:
	cd $(ROOT) && $(PYTHON) -m pytest $(LESSON)

unit:
	cd $(ROOT) && $(PYTHON) -m pytest -m unit $(LESSON)

integration:
	cd $(ROOT) && $(PYTHON) -m pytest -m integration $(LESSON)

regression:
	cd $(ROOT) && $(PYTHON) -m pytest -m regression $(LESSON)

# Rewrite tests/regression/golden after a deliberate change, then review the diff.
golden:
	cd $(ROOT) && UPDATE_GOLDEN=1 $(PYTHON) -m pytest -m regression $(LESSON)

INSTANCE  ?= lesson09
CONTAINER  = $(shell $(TF) output -raw container_name)

.PHONY: test unit integration regression golden image apply drift refresh-only converge cbd trigger protect release clean

image:
	cd $(ROOT) && docker build -t orders:dev apps/orders/go

apply:
	$(TF) init && $(TF) apply -var instance=$(INSTANCE)

# Change two things behind Terraform's back, then look at them as drift.
drift:
	docker update --restart=no $(CONTAINER)
	echo "edited by hand" > out/orders.conf

refresh-only:
	$(TF) plan -refresh-only -var instance=$(INSTANCE)

converge:
	$(TF) apply -var instance=$(INSTANCE)

# create_before_destroy: the 1.1.0 container starts before the 1.0.0 one is removed.
cbd:
	$(TF) apply -var instance=$(INSTANCE) -var app_version=1.1.0

# replace_triggered_by: a new config version replaces the container.
trigger:
	$(TF) apply -var instance=$(INSTANCE) -var config_version=v2

# prevent_destroy: this fails on purpose.
protect:
	-$(TF) destroy -var instance=$(INSTANCE)

# Let go of the protected volume deliberately, then destroy the rest and remove the volume by hand.
release:
	$(TF) state rm docker_volume.data
	$(TF) destroy -auto-approve -var instance=$(INSTANCE)
	docker volume rm $(INSTANCE)-orders-data

clean:
	rm -rf .terraform terraform.tfstate* tfplan out
