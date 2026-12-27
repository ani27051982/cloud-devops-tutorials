{{/*
Named templates for the orders chart. Author: Animesh Kumar Dubey

Call them with `include` (not `template`): include returns a string, so it can be
piped into nindent, quote or sha256sum; template writes straight into the output.
*/}}

{{- define "orders.name" -}}
{{- .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "orders.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "orders.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "orders.selectorLabels" -}}
app.kubernetes.io/name: {{ include "orders.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "orders.labels" -}}
helm.sh/chart: {{ include "orders.chart" . }}
{{ include "orders.selectorLabels" . }}
app.kubernetes.io/version: {{ include "orders.tag" . | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/* The image tag: image.tag, else the chart's appVersion. */}}
{{- define "orders.tag" -}}
{{- .Values.image.tag | default .Chart.AppVersion -}}
{{- end -}}

{{/* registry/repository:tag, failing the render with a clear message when repository is empty. */}}
{{- define "orders.image" -}}
{{- $repo := required "image.repository is required (for example: orders)" .Values.image.repository -}}
{{- if .Values.image.registry -}}
{{- printf "%s/%s:%s" (trimSuffix "/" .Values.image.registry) $repo (include "orders.tag" .) -}}
{{- else -}}
{{- printf "%s:%s" $repo (include "orders.tag" .) -}}
{{- end -}}
{{- end -}}

{{/*
A value as text. Helm reads every number in a values file as a float64, so toString prints 12345678
as 1.2345678e+07; toJson keeps the digits. A string is passed through unchanged.
*/}}
{{- define "orders.string" -}}
{{- if kindIs "string" . }}{{ . }}{{ else }}{{ toJson . }}{{ end -}}
{{- end -}}

{{/* The container's env list: fixed entries, the ConfigMap keys, then extraEnv sorted by name. */}}
{{- define "orders.env" -}}
- name: APP_VERSION
  value: {{ include "orders.tag" . | quote }}
- name: GREETING
  valueFrom:
    configMapKeyRef:
      name: {{ include "orders.fullname" . }}-config
      key: greeting
{{- range $name, $value := .Values.extraEnv }}
- name: {{ $name }}
  value: {{ include "orders.string" $value | quote }}
{{- end }}
{{- end -}}
