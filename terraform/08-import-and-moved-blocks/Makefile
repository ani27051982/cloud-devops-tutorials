# Lesson 08 targets: the test levels, an import walk-through with hand-made volumes, and the v1 -> v2 refactor.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/08-import-and-moved-blocks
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

VOLUME ?= cdt-legacy-data
WORK   := .work

.PHONY: test unit integration regression golden legacy import-plan import-apply generate refactor-v1 refactor-v2 clean

# 1. Make the "legacy" volume by hand, as someone did before Terraform.
legacy:
	docker volume create $(VOLUME)

# 2. Plan and apply the import (the plan says "will be imported", nothing else).
import-plan:
	cd import && $(TF) init && $(TF) plan -var legacy_volume_name=$(VOLUME)

import-apply:
	cd import && $(TF) apply -var legacy_volume_name=$(VOLUME)

# Let Terraform write the resource block for an import block that has none. It refuses to write into
# an existing file, so every run starts in an empty folder.
generate:
	rm -rf $(WORK)/generate && mkdir -p $(WORK)/generate && cp import/versions.tf $(WORK)/generate/
	printf 'import {\n  to = docker_volume.generated\n  id = "%s"\n}\n' $(VOLUME) > $(WORK)/generate/generate.tf
	cd $(WORK)/generate && $(TF) init && $(TF) plan -generate-config-out=generated.tf && cat generated.tf

# 3. Apply v1, then put v2's files in the same working directory and plan: moves, no destroys.
refactor-v1:
	rm -rf $(WORK)/refactor && mkdir -p $(WORK)/refactor && cp -r refactor/v1/. $(WORK)/refactor/
	cd $(WORK)/refactor && $(TF) init && $(TF) apply

refactor-v2:
	rm -f $(WORK)/refactor/*.tf && cp -r refactor/v2/. $(WORK)/refactor/
	cd $(WORK)/refactor && $(TF) init && $(TF) plan

clean:
	-cd import && $(TF) destroy -auto-approve -var legacy_volume_name=$(VOLUME)
	-docker volume rm $(VOLUME)
	rm -rf $(WORK) import/.terraform import/terraform.tfstate* import/tfplan
