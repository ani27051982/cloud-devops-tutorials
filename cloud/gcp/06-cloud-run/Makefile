# Make targets for cloud/gcp/06-cloud-run: the Cloud Run service YAML checker and a local run under the same container contract.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check service/orders.yaml (FILE=service/first-draft.yaml for the draft)
#   make capacity                                in flight and database connections at max scale
#   make image                                   build orders:dev from apps/orders/go
#   make run                                     run it the Cloud Run way: PORT=9090 injected, 10 s stop timeout
#   make probe                                   replay the startup and liveness probes against the running container
LESSON := cloud/gcp/06-cloud-run
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check capacity image run probe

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

FILE ?= service/orders.yaml

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import yaml; from run_lesson.checks import check_service; print('\n'.join(check_service(yaml.safe_load(open('$(LESSON)/$(FILE)')))) or 'no problems')"

capacity:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import json; from run_lesson import load; from run_lesson.checks import capacity; print(json.dumps(capacity(load()), indent=2))"

image:
	docker build -t orders:dev $(ROOT)/apps/orders/go

run: image
	docker run --rm --name cdt-run-orders -p 9090:9090 -e PORT=9090 -e DRAIN_DELAY_SECONDS=0 -e SHUTDOWN_GRACE_SECONDS=8 -e STARTUP_DELAY_SECONDS=5 --stop-timeout 10 orders:dev

probe:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from run_lesson import container, load; from run_lesson.probes import run; c = container(load()); [print(k, run(c[k], 'http://127.0.0.1:9090')) for k in ('startupProbe', 'livenessProbe')]"
