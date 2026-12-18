{{/*
Names and labels every chart in the platform uses. Author: Animesh Kumar Dubey
Called with the caller's context, so .Chart is the calling chart (orders-api, orders-worker).
*/}}
{{- define "common.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "common.selectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "common.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{ include "common.selectorLabels" . }}
app.kubernetes.io/component: {{ required "component is required" .Values.component }}
app.kubernetes.io/part-of: orders-platform
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- with (.Values.global).environment }}
environment: {{ . }}
{{- end }}
{{- end -}}
