# Make targets for cloud/gcp/05-firestore: tests, the index checker and the Firestore emulator.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make indexes                                which queries need composite indexes, and whether the file has them
#   make firestore-up | firestore-down           the Firestore emulator on :8080 (the tests otherwise start their own)
LESSON := cloud/gcp/05-firestore
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram indexes firestore-up firestore-down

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

FILE ?= firestore.indexes

indexes:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from firestore_lesson import index_file, queries; from firestore_lesson.indexes import check, required; [print(f\"{q['name']:45} {required(q) or 'single-field indexes'}\") for q in queries()]; print(); print('\n'.join(check(index_file('$(FILE)'), queries())) or 'index file: no problems')"

firestore-up:
	docker run -d --name cdt-firestore -p 127.0.0.1:8080:8080 gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators gcloud emulators firestore start --host-port=0.0.0.0:8080
	@echo "export FIRESTORE_EMULATOR_HOST=127.0.0.1:8080  # clients and the integration tests then use it"

firestore-down:
	docker rm -f cdt-firestore
