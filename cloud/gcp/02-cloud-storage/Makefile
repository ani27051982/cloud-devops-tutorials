# Make targets for cloud/gcp/02-cloud-storage: tests, the bucket checks, the lifecycle bill, a signed URL and fake-gcs-server.
# Author: Animesh Kumar Dubey
#
#   make setup                                   the provider's pinned SDKs and the test harness
#   make test | unit | integration | regression  pytest on this lesson, run from the repo root
#   make golden                                  rewrite tests/regression/golden after a deliberate change
#   make diagram                                 render docs/architecture.{png,svg}
#   make check                                   check config/bucket.json
#   make bill                                    the monthly bill with and without the lifecycle
#   make sign                                    a signed download URL with a throwaway key, step by step
#   make gcs-up | gcs-down                       fake-gcs-server on :4443 (the tests otherwise start their own)
LESSON := cloud/gcp/02-cloud-storage
ROOT := ../../..
PYTHON ?= python3

.PHONY: setup test unit integration regression golden diagram check bill sign gcs-up gcs-down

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

check:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from gcs_lesson import bucket_config; from gcs_lesson.checks import check_bucket; print('\n'.join(check_bucket(bucket_config())) or 'no problems')"

bill:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from gcs_lesson import bucket_config; from gcs_lesson.costs import monthly_bill; r = bucket_config()['lifecycle']['rule']; [print(f'day {d}: no lifecycle {monthly_bill([], d)[\"total_usd\"]:8.2f} USD, lesson lifecycle {monthly_bill(r, d)[\"total_usd\"]:8.2f} USD') for d in (90, 365, 730)]"

sign:
	cd $(ROOT) && PYTHONPATH=$(LESSON) $(PYTHON) -c "from datetime import datetime, timezone; from cryptography.hazmat.primitives.asymmetric import rsa; from gcs_lesson.signed import sign_v4; s = sign_v4(method='GET', bucket='orders-exports', blob='exports/2026-12-17.csv', signer='exports-signer@orders-prod.iam.gserviceaccount.com', private_key=rsa.generate_private_key(public_exponent=65537, key_size=2048), when=datetime.now(timezone.utc), expires_s=900); print(s['canonical_request'], '', s['string_to_sign'], '', s['url'], sep='\n')"

gcs-up:
	docker run -d --name cdt-fake-gcs -p 127.0.0.1:4443:4443 fsouza/fake-gcs-server:1.56.1 -scheme http -port 4443 -backend memory -external-url http://127.0.0.1:4443 -public-host 127.0.0.1:4443
	@echo "export STORAGE_EMULATOR_HOST=http://127.0.0.1:4443  # the integration tests then reuse it"

gcs-down:
	docker rm -f cdt-fake-gcs
