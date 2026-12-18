// Package v1alpha1 is the OrderService API: the custom resource the lesson 12 operator reconciles.
//
// Author: Animesh Kumar Dubey
//
// The JSON field names here must match config/crd/orderservices.yaml; a unit test
// compares the two, because nothing else keeps a hand-written CRD and the Go
// types in step.
package v1alpha1

import (
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime/schema"
	"sigs.k8s.io/controller-runtime/pkg/scheme"
)

// GroupVersion is the API group and version of OrderService.
var GroupVersion = schema.GroupVersion{Group: "cdt.example.com", Version: "v1alpha1"}

var (
	// SchemeBuilder registers the types with a runtime.Scheme.
	SchemeBuilder = &scheme.Builder{GroupVersion: GroupVersion}
	// AddToScheme adds OrderService and OrderServiceList to a scheme.
	AddToScheme = SchemeBuilder.AddToScheme
)

func init() {
	SchemeBuilder.Register(&OrderService{}, &OrderServiceList{})
}

// DefaultReplicas is used when spec.replicas is not set (the CRD also defaults it).
const DefaultReplicas int32 = 1

// ConditionAvailable is True when every desired orders pod is ready.
const ConditionAvailable = "Available"

// OrderServiceSpec is what the user asks for.
type OrderServiceSpec struct {
	// Replicas of the orders Deployment (0 to 10).
	Replicas *int32 `json:"replicas,omitempty"`
	// Image of the orders container.
	Image string `json:"image"`
	// Greeting is passed to orders as the GREETING environment variable.
	Greeting string `json:"greeting,omitempty"`
}

// OrderServiceStatus is what the operator observed.
type OrderServiceStatus struct {
	// ReadyReplicas copied from the Deployment.
	ReadyReplicas int32 `json:"readyReplicas,omitempty"`
	// ObservedGeneration is the generation of the spec the status describes.
	ObservedGeneration int64 `json:"observedGeneration,omitempty"`
	// Conditions: Available.
	Conditions []metav1.Condition `json:"conditions,omitempty"`
}

// OrderService runs one orders Deployment and its Service.
type OrderService struct {
	metav1.TypeMeta   `json:",inline"`
	metav1.ObjectMeta `json:"metadata,omitempty"`

	Spec   OrderServiceSpec   `json:"spec,omitempty"`
	Status OrderServiceStatus `json:"status,omitempty"`
}

// OrderServiceList is a list of OrderService.
type OrderServiceList struct {
	metav1.TypeMeta `json:",inline"`
	metav1.ListMeta `json:"metadata,omitempty"`
	Items           []OrderService `json:"items"`
}

// DesiredReplicas returns spec.replicas or the default.
func (o *OrderService) DesiredReplicas() int32 {
	if o.Spec.Replicas == nil {
		return DefaultReplicas
	}
	return *o.Spec.Replicas
}
