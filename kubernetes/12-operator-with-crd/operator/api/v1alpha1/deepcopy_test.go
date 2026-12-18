// Tests for the hand-written deep copy functions and the replica default.
//
// Author: Animesh Kumar Dubey
package v1alpha1

import (
	"testing"

	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
)

func TestDeepCopySharesNoPointersOrSlices(t *testing.T) {
	r := int32(2)
	in := &OrderService{
		ObjectMeta: metav1.ObjectMeta{Name: "orders", Labels: map[string]string{"a": "b"}},
		Spec:       OrderServiceSpec{Replicas: &r, Image: "orders:dev"},
		Status:     OrderServiceStatus{Conditions: []metav1.Condition{{Type: ConditionAvailable, Status: metav1.ConditionTrue}}},
	}
	out := in.DeepCopyObject().(*OrderService)
	*out.Spec.Replicas = 5
	out.Status.Conditions[0].Status = metav1.ConditionFalse
	out.Labels["a"] = "changed"
	if *in.Spec.Replicas != 2 || in.Status.Conditions[0].Status != metav1.ConditionTrue || in.Labels["a"] != "b" {
		t.Fatalf("changing the copy changed the original: %+v", in)
	}

	list := &OrderServiceList{Items: []OrderService{*in}}
	lc := list.DeepCopyObject().(*OrderServiceList)
	*lc.Items[0].Spec.Replicas = 9
	if *list.Items[0].Spec.Replicas != 2 {
		t.Fatal("list copy shares items with the original")
	}
}

func TestTypesAreRegistered(t *testing.T) {
	s := runtime.NewScheme()
	if err := AddToScheme(s); err != nil {
		t.Fatal(err)
	}
	for _, kind := range []string{"OrderService", "OrderServiceList"} {
		if !s.Recognizes(GroupVersion.WithKind(kind)) {
			t.Errorf("%s is not registered", kind)
		}
	}
}

func TestDesiredReplicasDefaultsToOne(t *testing.T) {
	if got := (&OrderService{}).DesiredReplicas(); got != DefaultReplicas || DefaultReplicas != 1 {
		t.Fatalf("DesiredReplicas() = %d", got)
	}
}
