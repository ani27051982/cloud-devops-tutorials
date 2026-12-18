# Lesson 06 targets: the test levels, terraform test with mocks, and the module against Moto.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/06-terraform-test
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

MOTO_IMAGE := motoserver/moto:5.2.7

.PHONY: test unit integration regression golden tf-test tf-test-verbose moto-up moto-down example clean

# terraform test with mock_provider: no endpoint, no credentials, no network after init.
tf-test:
	cd modules/artifact-bucket && $(TF) init && $(TF) test

tf-test-verbose:
	cd modules/artifact-bucket && $(TF) init && $(TF) test -verbose

moto-up:
	docker run -d --rm --name cdt-moto -p 5000:5000 $(MOTO_IMAGE)

moto-down:
	docker rm -f cdt-moto

# The same module, for real, against Moto on localhost:5000.
example:
	cd examples/moto && $(TF) init && $(TF) apply -auto-approve && $(TF) destroy -auto-approve

clean:
	rm -rf modules/artifact-bucket/.terraform examples/moto/.terraform examples/moto/terraform.tfstate*
