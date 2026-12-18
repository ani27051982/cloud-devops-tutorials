# Make targets for cloud/gcp/04-pubsub: tests, the topology checks and the Pub/Sub emulator.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check config/pubsub.yaml (FILE=first-draft for the draft)
#   make requests                                the CreateSubscription requests the config becomes
#   make pubsub-up | pubsub-down                 the Pub/Sub emulator on :8085 (the tests otherwise start their own)
LESSON := cloud/gcp/04-pubsub
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check requests pubsub-up pubsub-down

setup:
	$(PYTHON) -m pip install -r $(ROOT)/requirements-dev.txt -r ../requirements.txt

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

diagram:
	cd $(ROOT) && $(PYTHON) tools/render_diagrams.py --only $(LESSON)

FILE ?= pubsub

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from pubsub_lesson import load; from pubsub_lesson.topology import check; print('\n'.join(check(load('$(FILE)'))) or 'no problems')"

requests:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from pubsub_lesson import load; from pubsub_lesson.topology import subscription_request; [print(subscription_request('orders-prod', s), end='\n\n') for s in load()['subscriptions']]"

pubsub-up:
	docker run -d --name cdt-pubsub -p 127.0.0.1:8085:8085 gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators gcloud beta emulators pubsub start --host-port=0.0.0.0:8085 --project=cdt-lessons
	@echo "export PUBSUB_EMULATOR_HOST=127.0.0.1:8085  # clients and the integration tests then use it"

pubsub-down:
	docker rm -f cdt-pubsub
