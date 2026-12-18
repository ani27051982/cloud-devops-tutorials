# Targets for the build-scan-push lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make lint          actionlint and the repository rules on the example workflow
#   make gate          the gate on every fixture report (exit codes shown)
#   make scan          docker save orders:dev, Trivy JSON report, gate on CRITICAL
#   make sbom          Syft SPDX JSON for orders:dev
LESSON := cicd/05-build-scan-push
ROOT := ../..
PYTHON ?= python3
WORK ?= /tmp/c05
TRIVY := aquasec/trivy:0.77.0
SYFT := anchore/syft:v1.58.0
USER_ARGS := --user "$$(id -u):$$(id -g)"

.PHONY: test unit integration regression golden lint gate scan sbom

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

lint:
	$(PYTHON) ../_lib/lint_lesson.py .

gate:
	for r in fixtures/reports/*.json; do echo "== $$r"; $(PYTHON) scripts/trivy_gate.py $$r --fail-on CRITICAL --ignore-unfixed; echo "exit $$?"; done

$(WORK)/orders.tar:
	mkdir -p $(WORK)/cache
	docker save orders:dev -o $(WORK)/orders.tar

scan: $(WORK)/orders.tar
	docker run --rm $(USER_ARGS) -v $(WORK):/work $(TRIVY) image --cache-dir /work/cache --input /work/orders.tar --scanners vuln --ignore-unfixed --format json --output /work/trivy.json
	$(PYTHON) scripts/trivy_gate.py $(WORK)/trivy.json --fail-on CRITICAL --ignore-unfixed --allowlist allowlist.yaml

sbom: $(WORK)/orders.tar
	mkdir -p $(WORK)/tmp $(WORK)/cache
	docker run --rm $(USER_ARGS) -e SYFT_CHECK_FOR_APP_UPDATE=false -e TMPDIR=/work/tmp -e XDG_CACHE_HOME=/work/cache -v $(WORK):/work $(SYFT) scan docker-archive:/work/orders.tar -o spdx-json=/work/sbom.spdx.json
