// Command orders-operator runs the OrderService controller (lesson 12).
//
// Author: Animesh Kumar Dubey
//
// One manager, one controller, health probes on :8081 and Prometheus metrics on
// :8080. Leader election is off by default because the lesson runs one replica;
// turn it on (--leader-elect) before running two.
package main

import (
	"context"
	"flag"
	"os"

	appsv1 "k8s.io/api/apps/v1"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/client-go/rest"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/healthz"
	"sigs.k8s.io/controller-runtime/pkg/log/zap"
	metricsserver "sigs.k8s.io/controller-runtime/pkg/metrics/server"

	"github.com/ani27051982/cloud-devops-tutorials/kubernetes/12-operator-with-crd/operator/api/v1alpha1"
	"github.com/ani27051982/cloud-devops-tutorials/kubernetes/12-operator-with-crd/operator/internal/controller"
)

// exit is os.Exit; the tests replace it to see the exit code without ending the test binary.
var exit = os.Exit

func main() {
	if err := run(flag.CommandLine, os.Args[1:], ctrl.GetConfigOrDie, ctrl.SetupSignalHandler); err != nil {
		exit(1)
	}
}

// run is the whole program: it parses args into fs, builds the manager against the cluster
// config returns, and runs it until the context signals returns is done. An error has
// already been logged when run returns it.
func run(fs *flag.FlagSet, args []string, config func() *rest.Config, signals func() context.Context) error {
	var metricsAddr, probeAddr string
	var leaderElect bool
	fs.StringVar(&metricsAddr, "metrics-bind-address", ":8080", "address of the metrics endpoint (0 disables it)")
	fs.StringVar(&probeAddr, "health-probe-bind-address", ":8081", "address of /healthz and /readyz")
	fs.BoolVar(&leaderElect, "leader-elect", false, "elect one active replica through a Lease")
	opts := zap.Options{}
	opts.BindFlags(fs)
	if err := fs.Parse(args); err != nil {
		return err
	}
	ctrl.SetLogger(zap.New(zap.UseFlagOptions(&opts)))
	setupLog := ctrl.Log.WithName("setup")

	scheme := runtime.NewScheme()
	for _, add := range []func(*runtime.Scheme) error{corev1.AddToScheme, appsv1.AddToScheme, v1alpha1.AddToScheme} {
		if err := add(scheme); err != nil {
			setupLog.Error(err, "building scheme")
			return err
		}
	}

	mgr, err := ctrl.NewManager(config(), ctrl.Options{
		Scheme:                 scheme,
		Metrics:                metricsserver.Options{BindAddress: metricsAddr},
		HealthProbeBindAddress: probeAddr,
		LeaderElection:         leaderElect,
		LeaderElectionID:       "orders-operator.cdt.example.com",
	})
	if err != nil {
		setupLog.Error(err, "creating manager")
		return err
	}
	if err := (&controller.OrderServiceReconciler{Client: mgr.GetClient(), Scheme: scheme}).SetupWithManager(mgr); err != nil {
		setupLog.Error(err, "creating controller")
		return err
	}
	if err := mgr.AddHealthzCheck("healthz", healthz.Ping); err != nil {
		setupLog.Error(err, "adding health check")
		return err
	}
	if err := mgr.AddReadyzCheck("readyz", healthz.Ping); err != nil {
		setupLog.Error(err, "adding ready check")
		return err
	}

	setupLog.Info("starting manager")
	if err := mgr.Start(signals()); err != nil {
		setupLog.Error(err, "running manager")
		return err
	}
	return nil
}
