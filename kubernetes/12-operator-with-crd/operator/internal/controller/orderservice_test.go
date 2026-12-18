// Unit tests for the OrderService reconciler against controller-runtime's fake client.
//
// Author: Animesh Kumar Dubey
//
// The fake client stores objects in memory and honours the status subresource,
// so these tests cover what Reconcile writes, not what the real controllers
// (Deployment, ReplicaSet, garbage collector) do afterwards; the integration
// test on kind covers those.
package controller

import (
	"context"
	"testing"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/meta"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/types"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/client/fake"

	"github.com/ani27051982/cloud-devops-tutorials/kubernetes/12-operator-with-crd/operator/api/v1alpha1"
)

var key = types.NamespacedName{Namespace: "shop", Name: "orders"}

func newScheme(t *testing.T) *runtime.Scheme {
	t.Helper()
	s := runtime.NewScheme()
	for _, add := range []func(*runtime.Scheme) error{corev1.AddToScheme, appsv1.AddToScheme, v1alpha1.AddToScheme} {
		if err := add(s); err != nil {
			t.Fatal(err)
		}
	}
	return s
}

func orderService(replicas *int32, greeting string) *v1alpha1.OrderService {
	return &v1alpha1.OrderService{
		ObjectMeta: metav1.ObjectMeta{Name: key.Name, Namespace: key.Namespace, Generation: 1},
		Spec:       v1alpha1.OrderServiceSpec{Replicas: replicas, Image: "orders:dev", Greeting: greeting},
	}
}

func setup(t *testing.T, objs ...client.Object) (*OrderServiceReconciler, client.Client) {
	t.Helper()
	s := newScheme(t)
	c := fake.NewClientBuilder().WithScheme(s).WithObjects(objs...).
		WithStatusSubresource(&v1alpha1.OrderService{}, &appsv1.Deployment{}).Build()
	return &OrderServiceReconciler{Client: c, Scheme: s}, c
}

func reconcile(t *testing.T, r *OrderServiceReconciler) {
	t.Helper()
	res, err := r.Reconcile(context.Background(), ctrl.Request{NamespacedName: key})
	if err != nil {
		t.Fatalf("reconcile: %v", err)
	}
	if res.RequeueAfter != 0 {
		t.Fatalf("unexpected requeue: %+v", res)
	}
}

func get[T client.Object](t *testing.T, c client.Client, obj T) T {
	t.Helper()
	if err := c.Get(context.Background(), key, obj); err != nil {
		t.Fatalf("get %T: %v", obj, err)
	}
	return obj
}

func ptr(i int32) *int32 { return &i }

func env(d *appsv1.Deployment, name string) string {
	for _, e := range d.Spec.Template.Spec.Containers[0].Env {
		if e.Name == name {
			return e.Value
		}
	}
	return ""
}

func TestCreatesDeploymentAndServiceOwnedByTheOrderService(t *testing.T) {
	r, c := setup(t, orderService(ptr(2), "hi"))
	reconcile(t, r)

	d := get(t, c, &appsv1.Deployment{})
	if *d.Spec.Replicas != 2 {
		t.Errorf("replicas = %d, want 2", *d.Spec.Replicas)
	}
	ctr := d.Spec.Template.Spec.Containers[0]
	if ctr.Image != "orders:dev" || ctr.ImagePullPolicy != corev1.PullIfNotPresent {
		t.Errorf("image = %s (%s)", ctr.Image, ctr.ImagePullPolicy)
	}
	if env(d, "GREETING") != "hi" {
		t.Errorf("GREETING = %q", env(d, "GREETING"))
	}
	if *d.Spec.Template.Spec.AutomountServiceAccountToken {
		t.Error("orders pods must not get an API token")
	}
	want := Labels(orderService(nil, ""))
	for k, v := range want {
		if d.Spec.Selector.MatchLabels[k] != v || d.Spec.Template.Labels[k] != v {
			t.Errorf("label %s missing from selector or template", k)
		}
	}
	owner := metav1.GetControllerOf(d)
	if owner == nil || owner.Kind != "OrderService" || owner.Name != key.Name || owner.APIVersion != "cdt.example.com/v1alpha1" {
		t.Fatalf("controller owner = %+v", owner)
	}

	svc := get(t, c, &corev1.Service{})
	if svc.Spec.Selector["app.kubernetes.io/instance"] != key.Name || svc.Spec.Ports[0].Port != 80 {
		t.Errorf("service = %+v", svc.Spec)
	}
	if metav1.GetControllerOf(svc) == nil {
		t.Error("service has no controller owner, so it would not be garbage collected")
	}
}

func TestStatusReportsProgressingThenAvailable(t *testing.T) {
	r, c := setup(t, orderService(ptr(2), "hi"))
	reconcile(t, r)

	os := get(t, c, &v1alpha1.OrderService{})
	cond := meta.FindStatusCondition(os.Status.Conditions, v1alpha1.ConditionAvailable)
	if cond == nil || cond.Status != metav1.ConditionFalse || os.Status.ObservedGeneration != 1 {
		t.Fatalf("status before pods are ready = %+v", os.Status)
	}

	d := get(t, c, &appsv1.Deployment{})
	d.Status = appsv1.DeploymentStatus{ObservedGeneration: d.Generation, Replicas: 2, ReadyReplicas: 2, UpdatedReplicas: 2}
	if err := c.Status().Update(context.Background(), d); err != nil {
		t.Fatal(err)
	}
	reconcile(t, r)

	os = get(t, c, &v1alpha1.OrderService{})
	cond = meta.FindStatusCondition(os.Status.Conditions, v1alpha1.ConditionAvailable)
	if os.Status.ReadyReplicas != 2 || cond == nil || cond.Status != metav1.ConditionTrue {
		t.Fatalf("status after pods are ready = %+v", os.Status)
	}
}

func TestSpecChangesReachTheDeployment(t *testing.T) {
	r, c := setup(t, orderService(ptr(2), "hi"))
	reconcile(t, r)

	os := get(t, c, &v1alpha1.OrderService{})
	os.Spec.Replicas = ptr(3)
	os.Spec.Greeting = "hola"
	if err := c.Update(context.Background(), os); err != nil {
		t.Fatal(err)
	}
	reconcile(t, r)

	d := get(t, c, &appsv1.Deployment{})
	if *d.Spec.Replicas != 3 || env(d, "GREETING") != "hola" {
		t.Fatalf("replicas = %d, GREETING = %q; want 3, hola", *d.Spec.Replicas, env(d, "GREETING"))
	}
}

func TestManualEditsToTheDeploymentAreReverted(t *testing.T) {
	r, c := setup(t, orderService(ptr(2), "hi"))
	reconcile(t, r)

	d := get(t, c, &appsv1.Deployment{})
	d.Spec.Replicas = ptr(7)
	d.Spec.Template.Spec.Containers[0].Image = "orders:hotfix"
	if err := c.Update(context.Background(), d); err != nil {
		t.Fatal(err)
	}
	reconcile(t, r)

	d = get(t, c, &appsv1.Deployment{})
	if *d.Spec.Replicas != 2 || d.Spec.Template.Spec.Containers[0].Image != "orders:dev" {
		t.Fatalf("drift not reverted: replicas %d, image %s", *d.Spec.Replicas, d.Spec.Template.Spec.Containers[0].Image)
	}
}

func TestADeletedDeploymentIsRecreated(t *testing.T) {
	r, c := setup(t, orderService(ptr(1), ""))
	reconcile(t, r)
	if err := c.Delete(context.Background(), get(t, c, &appsv1.Deployment{})); err != nil {
		t.Fatal(err)
	}
	reconcile(t, r)
	get(t, c, &appsv1.Deployment{})
}

func TestSecondPassChangesNothing(t *testing.T) {
	r, c := setup(t, orderService(ptr(2), "hi"))
	reconcile(t, r)
	before := get(t, c, &appsv1.Deployment{}).ResourceVersion
	svcBefore := get(t, c, &corev1.Service{}).ResourceVersion
	osBefore := get(t, c, &v1alpha1.OrderService{}).ResourceVersion
	reconcile(t, r)
	if get(t, c, &appsv1.Deployment{}).ResourceVersion != before ||
		get(t, c, &corev1.Service{}).ResourceVersion != svcBefore ||
		get(t, c, &v1alpha1.OrderService{}).ResourceVersion != osBefore {
		t.Fatal("a reconcile with nothing to do wrote to the API server")
	}
}

func TestDefaultReplicasIsOne(t *testing.T) {
	r, c := setup(t, orderService(nil, ""))
	reconcile(t, r)
	if got := *get(t, c, &appsv1.Deployment{}).Spec.Replicas; got != v1alpha1.DefaultReplicas {
		t.Fatalf("replicas = %d, want %d", got, v1alpha1.DefaultReplicas)
	}
}

func TestAMissingOrderServiceIsNotAnError(t *testing.T) {
	r, _ := setup(t)
	reconcile(t, r)
}
