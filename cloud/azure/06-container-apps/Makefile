# Make targets for cloud/azure/06-container-apps: tests, the app YAML checker and a local run with the same probes.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check app/containerapp.yaml (FILE=app/first-draft.yaml for the draft)
#   make budgets                                 startup, drain and scale numbers the YAML commits to
#   make image                                   build orders:dev from apps/orders/go
#   make run                                     run it with the YAML's env on :8080 (Ctrl-C to stop)
#   make probe                                   replay the YAML's probes against the running container
LESSON := cloud/azure/06-container-apps
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check budgets image run probe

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

FILE ?= app/containerapp.yaml

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import yaml; from aca_lesson.checks import check_app; print('\n'.join(check_app(yaml.safe_load(open('$(LESSON)/$(FILE)')))) or 'no problems')"

budgets:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import json; from aca_lesson import load; from aca_lesson.probes import summary; print(json.dumps(summary(load('containerapp')), indent=2))"

image:
	docker build -t orders:dev $(ROOT)/apps/orders/go

run: image
	docker run --rm --name cdt-aca-orders -p 8080:8080 -e PORT=8080 -e DRAIN_DELAY_SECONDS=10 -e SHUTDOWN_GRACE_SECONDS=15 -e STARTUP_DELAY_SECONDS=5 --stop-timeout 35 orders:dev

probe:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from aca_lesson import load; from aca_lesson.probes import probes, run; c = load('containerapp')['properties']['template']['containers'][0]; [print(k, run(p, 'http://127.0.0.1:8080')) for k, p in probes(c).items()]"
