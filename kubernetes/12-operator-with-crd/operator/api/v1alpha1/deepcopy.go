// Deep copy functions for the OrderService types, written by hand instead of generated.
//
// Author: Animesh Kumar Dubey
//
// controller-gen would generate this file (zz_generated.deepcopy.go); it is
// short enough to read here. Every pointer and slice is copied, so a copy can
// be changed without touching the object in the informer cache.
package v1alpha1

import (
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
)

// DeepCopyInto copies the spec into out.
func (in *OrderServiceSpec) DeepCopyInto(out *OrderServiceSpec) {
	*out = *in
	if in.Replicas != nil {
		r := *in.Replicas
		out.Replicas = &r
	}
}

// DeepCopyInto copies the status into out.
func (in *OrderServiceStatus) DeepCopyInto(out *OrderServiceStatus) {
	*out = *in
	if in.Conditions != nil {
		out.Conditions = make([]metav1.Condition, len(in.Conditions))
		for i := range in.Conditions {
			in.Conditions[i].DeepCopyInto(&out.Conditions[i])
		}
	}
}

// DeepCopyInto copies the object into out.
func (in *OrderService) DeepCopyInto(out *OrderService) {
	*out = *in
	out.TypeMeta = in.TypeMeta
	in.ObjectMeta.DeepCopyInto(&out.ObjectMeta)
	in.Spec.DeepCopyInto(&out.Spec)
	in.Status.DeepCopyInto(&out.Status)
}

// DeepCopy returns a copy of the object.
func (in *OrderService) DeepCopy() *OrderService {
	if in == nil {
		return nil
	}
	out := new(OrderService)
	in.DeepCopyInto(out)
	return out
}

// DeepCopyObject implements runtime.Object.
func (in *OrderService) DeepCopyObject() runtime.Object {
	return in.DeepCopy()
}

// DeepCopyInto copies the list into out.
func (in *OrderServiceList) DeepCopyInto(out *OrderServiceList) {
	*out = *in
	out.TypeMeta = in.TypeMeta
	in.ListMeta.DeepCopyInto(&out.ListMeta)
	if in.Items != nil {
		out.Items = make([]OrderService, len(in.Items))
		for i := range in.Items {
			in.Items[i].DeepCopyInto(&out.Items[i])
		}
	}
}

// DeepCopy returns a copy of the list.
func (in *OrderServiceList) DeepCopy() *OrderServiceList {
	if in == nil {
		return nil
	}
	out := new(OrderServiceList)
	in.DeepCopyInto(out)
	return out
}

// DeepCopyObject implements runtime.Object.
func (in *OrderServiceList) DeepCopyObject() runtime.Object {
	return in.DeepCopy()
}

// DeepCopy returns a copy of the spec.
func (in *OrderServiceSpec) DeepCopy() *OrderServiceSpec {
	if in == nil {
		return nil
	}
	out := new(OrderServiceSpec)
	in.DeepCopyInto(out)
	return out
}

// DeepCopy returns a copy of the status.
func (in *OrderServiceStatus) DeepCopy() *OrderServiceStatus {
	if in == nil {
		return nil
	}
	out := new(OrderServiceStatus)
	in.DeepCopyInto(out)
	return out
}
