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

{{/*
A value as text. Helm reads every number in a values file as a float64, so toString prints 12345678
as 1.2345678e+07; toJson keeps the digits. A string is passed through unchanged.
*/}}
{{- define "common.string" -}}
{{- if kindIs "string" . }}{{ . }}{{ else }}{{ toJson . }}{{ end -}}
{{- end -}}
