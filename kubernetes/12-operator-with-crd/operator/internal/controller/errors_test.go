// Tests for the reconciler's error paths: an object being deleted, and API calls that fail.
//
// Author: Animesh Kumar Dubey
//
// controller-runtime's interceptor wraps the fake client, so one call can be made
// to fail the way the API server would (an outage, or a conflict on a stale write).
package controller

import (
	"context"
	"errors"
	"strings"
	"testing"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime/schema"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/client/fake"
	"sigs.k8s.io/controller-runtime/pkg/client/interceptor"

	"github.com/ani27051982/cloud-devops-tutorials/kubernetes/12-operator-with-crd/operator/api/v1alpha1"
)

var errOutage = errors.New("etcdserver: request timed out")

func setupWith(t *testing.T, funcs interceptor.Funcs, objs ...client.Object) (*OrderServiceReconciler, client.Client) {
	t.Helper()
	s := newScheme(t)
	c := fake.NewClientBuilder().WithScheme(s).WithObjects(objs...).
		WithStatusSubresource(&v1alpha1.OrderService{}, &appsv1.Deployment{}).
		WithInterceptorFuncs(funcs).Build()
	return &OrderServiceReconciler{Client: c, Scheme: s}, c
}

func failCreate[T client.Object](err error) interceptor.Funcs {
	return interceptor.Funcs{Create: func(ctx context.Context, c client.WithWatch, obj client.Object, opts ...client.CreateOption) error {
		if _, ok := obj.(T); ok {
			return err
		}
		return c.Create(ctx, obj, opts...)
	}}
}

func reconcileErr(t *testing.T, r *OrderServiceReconciler) error {
	t.Helper()
	_, err := r.Reconcile(context.Background(), ctrl.Request{NamespacedName: key})
	return err
}

func TestAnOrderServiceBeingDeletedIsLeftAlone(t *testing.T) {
	o := orderService(ptr(2), "hi")
	o.Finalizers = []string{"cdt.example.com/keep"}
	now := metav1.Now()
	o.DeletionTimestamp = &now
	r, c := setup(t, o)
	reconcile(t, r)
	if err := c.Get(context.Background(), key, &appsv1.Deployment{}); !apierrors.IsNotFound(err) {
		t.Fatalf("a deployment was created for an object being deleted: %v", err)
	}
}

func TestAFailedDeploymentWriteIsReturnedForARetry(t *testing.T) {
	r, c := setupWith(t, failCreate[*appsv1.Deployment](errOutage), orderService(ptr(2), "hi"))
	err := reconcileErr(t, r)
	if !errors.Is(err, errOutage) || !strings.HasPrefix(err.Error(), "deployment orders: ") {
		t.Fatalf("err = %v", err)
	}
	if err := c.Get(context.Background(), key, &corev1.Service{}); !apierrors.IsNotFound(err) {
		t.Fatalf("the service must wait for the deployment: %v", err)
	}
}

func TestAFailedServiceWriteIsReturnedForARetry(t *testing.T) {
	r, c := setupWith(t, failCreate[*corev1.Service](errOutage), orderService(ptr(2), "hi"))
	err := reconcileErr(t, r)
	if !errors.Is(err, errOutage) || !strings.HasPrefix(err.Error(), "service orders: ") {
		t.Fatalf("err = %v", err)
	}
	get(t, c, &appsv1.Deployment{}) // written before the service failed
}

func failStatus(err error) interceptor.Funcs {
	return interceptor.Funcs{SubResourceUpdate: func(ctx context.Context, c client.Client, sub string, obj client.Object,
		opts ...client.SubResourceUpdateOption) error {
		if _, ok := obj.(*v1alpha1.OrderService); ok && sub == "status" {
			return err
		}
		return c.SubResource(sub).Update(ctx, obj, opts...)
	}}
}

func TestAStatusConflictIsLeftToTheNewerVersion(t *testing.T) {
	conflict := apierrors.NewConflict(schema.GroupResource{Group: "cdt.example.com", Resource: "orderservices"},
		key.Name, errors.New("the object has been modified"))
	r, c := setupWith(t, failStatus(conflict), orderService(ptr(2), "hi"))
	reconcile(t, r)
	if got := get(t, c, &v1alpha1.OrderService{}); len(got.Status.Conditions) != 0 {
		t.Fatalf("status was written despite the conflict: %+v", got.Status)
	}
}

func TestAFailedStatusWriteIsReturnedForARetry(t *testing.T) {
	r, _ := setupWith(t, failStatus(errOutage), orderService(ptr(2), "hi"))
	err := reconcileErr(t, r)
	if !errors.Is(err, errOutage) || !strings.HasPrefix(err.Error(), "status: ") {
		t.Fatalf("err = %v", err)
	}
}

func TestObjectsThatBelongToSomebodyElseAreLeftAlone(t *testing.T) {
	theirs := metav1.ObjectMeta{Name: key.Name, Namespace: key.Namespace, Labels: map[string]string{"team": "billing"}}
	for name, obj := range map[string]client.Object{
		"deployment orders: ": &appsv1.Deployment{ObjectMeta: theirs},
		"service orders: ":    &corev1.Service{ObjectMeta: theirs},
	} {
		r, c := setup(t, orderService(ptr(2), "hi"), obj)
		err := reconcileErr(t, r)
		if err == nil || !strings.HasPrefix(err.Error(), name+"exists already") {
			t.Fatalf("%s err = %v", name, err)
		}
		got := obj.DeepCopyObject().(client.Object)
		if err := c.Get(context.Background(), key, got); err != nil {
			t.Fatal(err)
		}
		if len(got.GetOwnerReferences()) != 0 || len(got.GetLabels()) != 1 {
			t.Fatalf("%s was changed: owners %v, labels %v", name, got.GetOwnerReferences(), got.GetLabels())
		}
	}
}
