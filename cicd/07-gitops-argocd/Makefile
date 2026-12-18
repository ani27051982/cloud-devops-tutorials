# Targets for the GitOps lesson (see CONTRIBUTING.md). Run them from this folder.
# Author: Animesh Kumar Dubey
#
#   make test | unit | integration | regression | golden
#   make check          offline: can the Application sync under its project?
#   make install-argocd Argo CD v3.6.7 core on the current cluster (server-side apply)
#   make git-server     the in-cluster Git server, seeded with gitops-repo/apps/orders
#   make app            the AppProject and the Application
#   make status         sync status, health and revision
#   make drift          scale by hand and watch self-heal undo it
#   make scale-in-git   commit replicas: 3 and ask Argo CD to refresh
#   make clean          delete the Application, the project and both namespaces
LESSON := cicd/07-gitops-argocd
ROOT := ../..
PYTHON ?= python3

.PHONY: test unit integration regression golden check install-argocd git-server app status drift scale-in-git clean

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

check:
	kustomize build gitops-repo/apps/orders > /tmp/c07-rendered.yaml
	$(PYTHON) scripts/check_app.py argocd-apps/application.yaml argocd-apps/project.yaml /tmp/c07-rendered.yaml

install-argocd:
	kubectl apply --server-side --force-conflicts -k argocd
	kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
	kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=300s

git-server:
	kubectl apply -f git-server/git-server.yaml
	kubectl -n c07-git create configmap orders-gitops-seed --from-file=gitops-repo/apps/orders --dry-run=client -o yaml | kubectl apply -f -
	kubectl -n c07-git rollout status deployment/git-server --timeout=300s
	kubectl create namespace c07-orders --dry-run=client -o yaml | kubectl apply -f -

app:
	kubectl apply -f argocd-apps/project.yaml -f argocd-apps/application.yaml

status:
	kubectl -n argocd get application orders -o jsonpath='{.status.sync.status} {.status.health.status} {.status.sync.revision}{"\n"}'
	kubectl -n c07-orders get deployment orders

drift:
	kubectl -n c07-orders scale deployment/orders --replicas=0
	kubectl -n c07-orders get deployment orders -w --request-timeout=30s || true

scale-in-git:
	scripts/git-commit.sh "sed -i 's/replicas: 2/replicas: 3/' apps/orders/deployment.yaml" "orders: 3 replicas"
	kubectl -n argocd annotate application orders argocd.argoproj.io/refresh=normal --overwrite

clean:
	kubectl -n argocd delete application orders --ignore-not-found
	kubectl -n argocd delete appproject orders --ignore-not-found
	kubectl delete namespace c07-orders c07-git --ignore-not-found --wait=false
