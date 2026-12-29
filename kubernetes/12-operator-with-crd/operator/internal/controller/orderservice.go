// Package controller reconciles OrderService objects into an orders Deployment and Service.
//
// Author: Animesh Kumar Dubey
//
// Reconcile is level-based: it reads the OrderService, computes what the
// Deployment and Service must look like, makes them so (create or update), and
// copies the Deployment's state back into status. It runs again whenever the
// OrderService or anything it owns changes, so manual edits to the Deployment
// are reverted and deleted children are recreated.
package controller

import (
	"context"
	"fmt"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/equality"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	"k8s.io/apimachinery/pkg/api/meta"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/util/intstr"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/controller/controllerutil"
	"sigs.k8s.io/controller-runtime/pkg/log"

	"github.com/ani27051982/cloud-devops-tutorials/kubernetes/12-operator-with-crd/operator/api/v1alpha1"
)

// ManagedBy is the value of app.kubernetes.io/managed-by on everything the operator creates.
const ManagedBy = "orders-operator"

// OrderServiceReconciler makes the cluster match each OrderService.
type OrderServiceReconciler struct {
	client.Client
	Scheme *runtime.Scheme
}

// Labels selects the pods of one OrderService.
func Labels(o *v1alpha1.OrderService) map[string]string {
	return map[string]string{
		"app.kubernetes.io/name":       "orders",
		"app.kubernetes.io/instance":   o.Name,
		"app.kubernetes.io/managed-by": ManagedBy,
	}
}

// Reconcile is called with the name of an OrderService whenever it or one of its children changes.
func (r *OrderServiceReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	logger := log.FromContext(ctx)

	var osvc v1alpha1.OrderService
	if err := r.Get(ctx, req.NamespacedName, &osvc); err != nil {
		// Deleted: the Deployment and Service go with it through their owner references.
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}
	if !osvc.DeletionTimestamp.IsZero() {
		return ctrl.Result{}, nil
	}

	deploy := &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: osvc.Name, Namespace: osvc.Namespace}}
	op, err := controllerutil.CreateOrUpdate(ctx, r.Client, deploy, func() error {
		if err := mustBeOurs(&osvc, deploy); err != nil {
			return err
		}
		mutateDeployment(&osvc, deploy)
		return controllerutil.SetControllerReference(&osvc, deploy, r.Scheme)
	})
	if err != nil {
		return ctrl.Result{}, fmt.Errorf("deployment %s: %w", deploy.Name, err)
	}
	if op != controllerutil.OperationResultNone {
		logger.Info("deployment reconciled", "operation", op, "replicas", osvc.DesiredReplicas())
	}

	svc := &corev1.Service{ObjectMeta: metav1.ObjectMeta{Name: osvc.Name, Namespace: osvc.Namespace}}
	op, err = controllerutil.CreateOrUpdate(ctx, r.Client, svc, func() error {
		if err := mustBeOurs(&osvc, svc); err != nil {
			return err
		}
		mutateService(&osvc, svc)
		return controllerutil.SetControllerReference(&osvc, svc, r.Scheme)
	})
	if err != nil {
		return ctrl.Result{}, fmt.Errorf("service %s: %w", svc.Name, err)
	}
	if op != controllerutil.OperationResultNone {
		logger.Info("service reconciled", "operation", op)
	}

	return ctrl.Result{}, r.updateStatus(ctx, &osvc, deploy)
}

// mustBeOurs refuses an object that exists already and is not controlled by this
// OrderService. Somebody else made it: taking it over would replace their pods, and
// deleting the OrderService would then delete it.
func mustBeOurs(osvc *v1alpha1.OrderService, obj client.Object) error {
	if obj.GetResourceVersion() == "" || metav1.IsControlledBy(obj, osvc) {
		return nil
	}
	return fmt.Errorf("exists already and does not belong to OrderService %s", osvc.Name)
}

func (r *OrderServiceReconciler) updateStatus(ctx context.Context, osvc *v1alpha1.OrderService, deploy *appsv1.Deployment) error {
	want := osvc.Status.DeepCopy()
	want.ReadyReplicas = deploy.Status.ReadyReplicas
	want.ObservedGeneration = osvc.Generation
	cond := metav1.Condition{
		Type:               v1alpha1.ConditionAvailable,
		Status:             metav1.ConditionFalse,
		Reason:             "Progressing",
		Message:            fmt.Sprintf("%d of %d replicas ready", deploy.Status.ReadyReplicas, osvc.DesiredReplicas()),
		ObservedGeneration: osvc.Generation,
	}
	if deploy.Status.ObservedGeneration >= deploy.Generation && deploy.Status.ReadyReplicas == osvc.DesiredReplicas() &&
		deploy.Status.UpdatedReplicas == osvc.DesiredReplicas() {
		cond.Status, cond.Reason = metav1.ConditionTrue, "AllReplicasReady"
	}
	meta.SetStatusCondition(&want.Conditions, cond)
	if equality.Semantic.DeepEqual(*want, osvc.Status) {
		return nil
	}
	osvc.Status = *want
	if err := r.Status().Update(ctx, osvc); err != nil {
		if apierrors.IsConflict(err) {
			return nil // a newer version is already queued; it will write the status
		}
		return fmt.Errorf("status: %w", err)
	}
	return nil
}

// mutateDeployment sets only the fields the operator owns, so server-side
// defaults (and fields other tools add) do not cause an update on every pass.
func mutateDeployment(osvc *v1alpha1.OrderService, d *appsv1.Deployment) {
	labels := Labels(osvc)
	if d.Labels == nil {
		d.Labels = map[string]string{}
	}
	for k, v := range labels {
		d.Labels[k] = v
	}
	replicas := osvc.DesiredReplicas()
	d.Spec.Replicas = &replicas
	if d.ResourceVersion == "" { // not created yet: the selector is immutable afterwards
		d.Spec.Selector = &metav1.LabelSelector{MatchLabels: labels}
	}
	if d.Spec.Template.Labels == nil {
		d.Spec.Template.Labels = map[string]string{}
	}
	for k, v := range labels {
		d.Spec.Template.Labels[k] = v
	}

	pod := &d.Spec.Template.Spec
	no, yes := false, true
	pod.AutomountServiceAccountToken = &no
	pod.SecurityContext = &corev1.PodSecurityContext{
		RunAsNonRoot:   &yes,
		SeccompProfile: &corev1.SeccompProfile{Type: corev1.SeccompProfileTypeRuntimeDefault},
	}

	var c *corev1.Container
	for i := range pod.Containers {
		if pod.Containers[i].Name == "orders" {
			c = &pod.Containers[i]
		}
	}
	if c == nil {
		pod.Containers = append(pod.Containers, corev1.Container{Name: "orders"})
		c = &pod.Containers[len(pod.Containers)-1]
	}
	c.Image = osvc.Spec.Image
	c.ImagePullPolicy = corev1.PullIfNotPresent
	c.Ports = []corev1.ContainerPort{{Name: "http", ContainerPort: 8080, Protocol: corev1.ProtocolTCP}}
	c.Env = []corev1.EnvVar{{Name: "GREETING", Value: osvc.Spec.Greeting}}
	c.ReadinessProbe = &corev1.Probe{
		ProbeHandler: corev1.ProbeHandler{HTTPGet: &corev1.HTTPGetAction{
			Path: "/healthz/ready", Port: intstr.FromString("http"), Scheme: corev1.URISchemeHTTP,
		}},
		PeriodSeconds: 2, TimeoutSeconds: 1, SuccessThreshold: 1, FailureThreshold: 3,
	}
	c.Resources = corev1.ResourceRequirements{
		Requests: corev1.ResourceList{
			corev1.ResourceCPU:    resource.MustParse("50m"),
			corev1.ResourceMemory: resource.MustParse("32Mi"),
		},
		Limits: corev1.ResourceList{corev1.ResourceMemory: resource.MustParse("64Mi")},
	}
	c.SecurityContext = &corev1.SecurityContext{
		AllowPrivilegeEscalation: &no,
		ReadOnlyRootFilesystem:   &yes,
		Capabilities:             &corev1.Capabilities{Drop: []corev1.Capability{"ALL"}},
	}
}

func mutateService(osvc *v1alpha1.OrderService, s *corev1.Service) {
	labels := Labels(osvc)
	if s.Labels == nil {
		s.Labels = map[string]string{}
	}
	for k, v := range labels {
		s.Labels[k] = v
	}
	s.Spec.Selector = labels
	s.Spec.Ports = []corev1.ServicePort{{
		Name: "http", Port: 80, TargetPort: intstr.FromString("http"), Protocol: corev1.ProtocolTCP,
	}}
}

// SetupWithManager watches OrderServices and the Deployments and Services they own.
func (r *OrderServiceReconciler) SetupWithManager(mgr ctrl.Manager) error {
	return ctrl.NewControllerManagedBy(mgr).
		For(&v1alpha1.OrderService{}).
		Owns(&appsv1.Deployment{}).
		Owns(&corev1.Service{}).
		Named("orderservice").
		Complete(r)
}
