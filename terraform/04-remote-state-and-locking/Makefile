# Lesson 04 targets: the test levels, Moto, and the bootstrap -> network -> app flow with a lock demo.
# Author: Animesh Kumar Dubey
#
# Tests run from the repository root so the root conftest.py marks them by folder.
# By-hand targets run in this folder; state, plans and out/ are git-ignored.

LESSON := terraform/04-remote-state-and-locking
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
BACKEND    := -backend-config=../moto.s3.tfbackend

.PHONY: test unit integration regression golden moto-up moto-down bootstrap network app lock-demo destroy clean

# Moto on localhost:5000, the endpoint moto.s3.tfbackend and the variables default to.
moto-up:
	docker run -d --rm --name cdt-moto -p 5000:5000 $(MOTO_IMAGE)
	until curl -fs http://localhost:5000/moto-api/ >/dev/null; do sleep 1; done

moto-down:
	docker rm -f cdt-moto

bootstrap:
	cd bootstrap && $(TF) init && $(TF) apply -auto-approve

network:
	cd network && $(TF) init $(BACKEND) && $(TF) apply -auto-approve

app:
	cd app && $(TF) init $(BACKEND) && $(TF) apply -auto-approve

# Two applies of app at once: the second one fails with "Error acquiring the state lock".
# -replace runs the slow step again every time, so a second demo also has a lock to meet; `wait`
# keeps make from returning while the first apply still holds the lock.
lock-demo:
	cd app && { $(TF) apply -auto-approve -replace=terraform_data.slow_step -var apply_delay_seconds=30 & \
	  sleep 10; $(TF) apply -auto-approve -lock-timeout=0s -var apply_delay_seconds=30; wait; }

destroy:
	cd app && $(TF) destroy -auto-approve
	cd network && $(TF) destroy -auto-approve
	cd bootstrap && $(TF) destroy -auto-approve

clean:
	rm -rf */.terraform */terraform.tfstate* */tfplan */.apply-in-progress
