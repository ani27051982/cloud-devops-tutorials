# Targets for the hooks-and-migrations lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make db | install | upgrade | migrations | jobs   do the release by hand on kind (namespace h04-demo)
LESSON := helm/04-hooks-and-migrations
ROOT := ../..
PYTHON ?= python3
NS ?= h04-demo

.PHONY: test unit integration regression golden db install upgrade migrations jobs uninstall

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

db:
	helm install db charts/postgres -n $(NS) --create-namespace --set auth.password=$$(openssl rand -hex 16) --wait --timeout 5m

install:
	helm install orders charts/orders -n $(NS) --set database.existingSecret=db-postgres --wait --timeout 8m
	kubectl logs -n $(NS) job/orders-migrate

upgrade:
	helm upgrade orders charts/orders -n $(NS) --reuse-values -f examples/values-v2.yaml --wait --timeout 8m
	kubectl logs -n $(NS) job/orders-migrate

migrations:
	kubectl exec -n $(NS) db-postgres-0 -- psql -U orders -d orders -c 'SELECT * FROM schema_migrations ORDER BY version'

jobs:
	kubectl get jobs,pods -n $(NS) -o wide

uninstall:
	-helm uninstall orders -n $(NS) --wait
	-helm uninstall db -n $(NS) --wait
	kubectl delete namespace $(NS) --wait=false
