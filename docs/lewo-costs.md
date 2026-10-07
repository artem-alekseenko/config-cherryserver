# Lewo monthly cost worksheet

Hard ceiling: USD 100/month near 1,000 first-year users. The Lewo source estimate
is USD 54/month total with USD 15/month reserved for telemetry sinks, but it is
an envelope, not accepted vendor pricing.

| Line | Planning USD/month | Owner evidence required |
|---|---:|---|
| existing VPS allocation | 29 | invoice and capacity headroom |
| backup/object storage | 5 | selected S3 SKU, requests, egress, versioning |
| DNS/TLS | 0 | DNS registrar allocation; Let's Encrypt has no cert fee |
| Loki/Tempo object storage and traffic | 15 | selected SKU and measured ingest |
| contingency | 5 | retained until post-rollout measurements |
| total | 54 | must remain ≤100 |

Update this worksheet with actual SKUs, retention volume, request charges, and
egress before closing the cost gate.
