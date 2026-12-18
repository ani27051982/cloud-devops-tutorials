# Make targets for cloud/aws/06-ecs-fargate: tests, the image with its health check, and the checker.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make image                                  build orders:dev, then orders-ecs:dev (adds /healthcheck)
#   make run                                    run it like the task: health status in `docker ps`
#   make check                                  run the task definition checker
#   make moto-up | moto-down                    a Moto server on :5000 for the integration tests
LESSON := cloud/aws/06-ecs-fargate
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram image run check moto-up moto-down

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

image:
	docker build -t orders:dev $(ROOT)/apps/orders/go
	docker build -t orders-ecs:dev .

run: image
	docker run --rm -p 8080:8080 -e PORT=8080 -e DRAIN_DELAY_SECONDS=10 -e SHUTDOWN_GRACE_SECONDS=15 --stop-timeout 40 orders-ecs:dev

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from ecs_lesson import load; from ecs_lesson.checks import check_task_definition as t, check_service as s; td=load('orders'); print(t(td) + s(load('service'), td, load('target-group')) or 'task definition and service: no problems')"

moto-up:
	docker run -d --name cdt-moto -p 5000:5000 motoserver/moto:5.2.7
	@echo "export MOTO_ENDPOINT=http://127.0.0.1:5000  # the integration tests then reuse it"

moto-down:
	docker rm -f cdt-moto
