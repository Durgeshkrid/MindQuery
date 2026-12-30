-- Tenant-aware session metadata. AuthStore.initialize applies these additions
-- conditionally for SQLite databases that already contain auth_sessions.
CREATE INDEX IF NOT EXISTS ix_auth_sessions_user
    ON auth_sessions(tenant_id, user_id, revoked_at);
