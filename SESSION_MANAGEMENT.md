# Tenant-wise session management

QueryMind now stores session policy on each tenant record under `session_config`:

- `session_timeout_minutes`: absolute lifetime from session creation.
- `idle_timeout_minutes`: maximum inactivity window.
- `max_concurrent_sessions`: active sessions allowed per tenant user. When the limit is reached, the oldest active session(s) are revoked.
- `remember_me_enabled`: permits the client to persist the bearer token across browser restarts. It does not change either expiry limit.
- `session_enabled`: blocks new sessions and revokes access to existing sessions when disabled.

For tenants migrated from earlier QueryMind versions, defaults are 480 minutes absolute, 30 minutes idle, 5 concurrent sessions, Remember Me disabled, and sessions enabled. No tenant-specific values are hardcoded in request handling; defaults are applied only when a legacy tenant has no saved policy.

Session tokens are random bearer values. Only SHA-256 token hashes are stored. Session timestamps are UTC ISO-8601 values. Absolute expiry is immutable; meaningful authenticated API activity can move only the idle expiry, capped by absolute expiry. `/auth/me`, logout, and background requests do not refresh activity.

The migration is applied by `AuthStore.initialize()` and upgrades existing SQLite `auth_sessions` tables in place. The tenant policy is stored in the existing tenant master JSON record, so no duplicate tenant table is introduced.

Protected workspace execution endpoints validate tenant, user, selected role, revocation, absolute expiry, idle expiry, and session-enabled policy server-side. Expired sessions return:

`Your session has expired. Please log in again.`

Run backend tests from `backend/` with:

```bash
python -m pytest -q
```
