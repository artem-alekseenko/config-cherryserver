# Lewo selected production products

| Concern | Product | Version/pin state |
|---|---|---|
| TLS proxy | host nginx | existing nginx.org mainline policy; exact installed package recorded by Ansible |
| database/client | PostgreSQL | `19.0` at the reviewed immutable digest |
| OTLP | OpenTelemetry Collector Contrib | `0.166.0` at the registry manifest digest; production config contains no debug exporter |
| JSON logs | Grafana Alloy | `1.22.0` at the registry manifest digest |
| log store | Grafana Loki | `3.7.11`; S3-compatible storage; registry manifest digest |
| trace store | Grafana Tempo | `3.1.1`; S3-compatible storage; registry manifest digest |
| metrics/UI | existing Prometheus/Grafana | preserved in the monitoring role |
| object transfer | MinIO Client | `RELEASE.2025-08-13T08-35-41Z` built from `images/lewo-minio-client` with `jq`; GHCR digest pinned in inventory |

Deployment validation rejects every placeholder and non-digest image. Loki keeps
logs 60 days and Tempo keeps traces 14 days from the central lifecycle inventory.
The application stays vendor-neutral: JSON stdout and OTLP HTTP/protobuf only.
Collector export queues/retries prevent a transient trace-sink error from being
on the request response path.

Loki/Tempo rebuild from retained object blocks and configuration. Quarterly
operations must test access to a copied test prefix/bucket without overwriting
production; a total loss beyond object-store durability is accepted only if the
owner explicitly classifies telemetry as reconstructible/non-authoritative.
