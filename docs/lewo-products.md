# Lewo selected production products

| Concern | Product | Version/pin state |
|---|---|---|
| TLS proxy | host nginx | existing nginx.org mainline policy; exact installed package recorded by Ansible |
| database/client | PostgreSQL | `18.4` at the reviewed immutable digest |
| OTLP | OpenTelemetry Collector Contrib | `0.158.0`; immutable digest remains an owner input; production config contains no debug exporter |
| JSON logs | Grafana Alloy | `1.11.3`; immutable digest remains an owner input |
| log store | Grafana Loki | `3.5.7`; S3-compatible storage; immutable digest remains an owner input |
| trace store | Grafana Tempo | `2.9.0`; S3-compatible storage; immutable digest remains an owner input |
| metrics/UI | existing Prometheus/Grafana | preserved in the monitoring role |
| object transfer | MinIO Client | dated release; immutable digest remains an owner input |

Deployment validation rejects every placeholder and non-digest image. Loki keeps
logs 60 days and Tempo keeps traces 14 days from the central lifecycle inventory.
The application stays vendor-neutral: JSON stdout and OTLP HTTP/protobuf only.
Collector export queues/retries prevent a transient trace-sink error from being
on the request response path.

Loki/Tempo rebuild from retained object blocks and configuration. Quarterly
operations must test access to a copied test prefix/bucket without overwriting
production; a total loss beyond object-store durability is accepted only if the
owner explicitly classifies telemetry as reconstructible/non-authoritative.
