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

func TestDeepCopyOfNilIsNil(t *testing.T) {
	if (*OrderService)(nil).DeepCopy() != nil || (*OrderServiceList)(nil).DeepCopy() != nil ||
		(*OrderServiceSpec)(nil).DeepCopy() != nil || (*OrderServiceStatus)(nil).DeepCopy() != nil {
		t.Fatal("a nil object must copy to nil")
	}
}

func TestSpecAndStatusCopiesAreIndependent(t *testing.T) {
	r := int32(3)
	spec := &OrderServiceSpec{Replicas: &r, Image: "orders:dev", Greeting: "hi"}
	sc := spec.DeepCopy()
	*sc.Replicas = 4
	if *spec.Replicas != 3 || sc.Image != "orders:dev" || sc.Greeting != "hi" {
		t.Fatalf("spec copy = %+v, original = %+v", sc, spec)
	}
	if (&OrderServiceSpec{}).DeepCopy().Replicas != nil {
		t.Fatal("an unset replicas must stay unset")
	}

	status := &OrderServiceStatus{ReadyReplicas: 1, ObservedGeneration: 2,
		Conditions: []metav1.Condition{{Type: ConditionAvailable, Status: metav1.ConditionFalse}}}
	st := status.DeepCopy()
	st.Conditions[0].Status = metav1.ConditionTrue
	if status.Conditions[0].Status != metav1.ConditionFalse || st.ReadyReplicas != 1 || st.ObservedGeneration != 2 {
		t.Fatalf("status copy = %+v, original = %+v", st, status)
	}
}

func TestAnEmptyListCopiesWithoutItems(t *testing.T) {
	in := &OrderServiceList{ListMeta: metav1.ListMeta{ResourceVersion: "7"}}
	out := in.DeepCopyObject().(*OrderServiceList)
	if out.Items != nil || out.ResourceVersion != "7" {
		t.Fatalf("copy = %+v", out)
	}
}

func TestDesiredReplicasFollowsTheSpec(t *testing.T) {
	r := int32(4)
	if got := (&OrderService{Spec: OrderServiceSpec{Replicas: &r}}).DesiredReplicas(); got != 4 {
		t.Fatalf("DesiredReplicas() = %d, want 4", got)
	}
}
