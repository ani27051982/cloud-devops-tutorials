# Make targets for cloud/azure/02-blob-storage: tests, the bill model and Azurite.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make bill                                    the monthly bill under three lifecycle policies
#   make check                                   the account and lifecycle checks on config/*.json
#   make azurite-up | azurite-down               Azurite (blob) on :10000
LESSON := cloud/azure/02-blob-storage
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram bill check azurite-up azurite-down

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

bill:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from blob_lesson import config; from blob_lesson.tiers import monthly_bill; b=config('lifecycle')['rules'][0]['definition']['actions']['baseBlob']; [print(n, monthly_bill(p, 365)) for n, p in (('no policy', {}), ('lesson policy', b))]"

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from blob_lesson import config; from blob_lesson.checks import check_account, check_lifecycle; print(check_account(config('account')) + check_lifecycle(config('lifecycle')) or 'account and lifecycle: no problems')"

azurite-up:
	docker run -d --name cdt-azurite -p 10000:10000 mcr.microsoft.com/azure-storage/azurite:3.38.0 azurite-blob --blobHost 0.0.0.0 --inMemoryPersistence
	@echo "export AZURITE_BLOB_ENDPOINT=http://127.0.0.1:10000/devstoreaccount1"

azurite-down:
	docker rm -f cdt-azurite
