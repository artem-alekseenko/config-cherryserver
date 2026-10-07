# Lewo rollback runbook

Release metadata keeps current and previous immutable image digests. A digest
rollback is allowed only with the separate `lewo_rollback_approved=true` switch
and reviewed `lewo_migrations_backward_compatible=true`; use
`ansible/playbooks/lewo-rollback.yml`. It recreates only `app`, waits for exact
readiness, records a result, and never removes volumes.

If migrations are not backward compatible, do not start the previous image.
Keep the last known-good nginx file or enter a reviewed maintenance/write-pause,
then choose a forward fix or an explicitly reviewed encrypted restore. Preserve
all database volumes and backup evidence. Never use `docker compose down -v`.
