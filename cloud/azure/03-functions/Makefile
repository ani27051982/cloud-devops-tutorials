# Make targets for cloud/azure/03-functions: tests and the app in the Functions host image.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make image                                   build orders-func:dev (the Functions host with this app)
#   make functions                               print the function.json the host builds for each function
LESSON := cloud/azure/03-functions
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram image functions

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
	docker build -t orders-func:dev .

functions:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "import function_app; from orders_fn import indexed; [print(f.get_function_json()) for f in indexed(function_app.app).values()]"
