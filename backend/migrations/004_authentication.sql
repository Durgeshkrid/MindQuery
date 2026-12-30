CREATE TABLE IF NOT EXISTS auth_challenges (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    method TEXT NOT NULL,
    destination TEXT NOT NULL,
    otp_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    consumed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_auth_challenges_user
    ON auth_challenges(tenant_id, user_id, created_at);

CREATE TABLE IF NOT EXISTS auth_sessions (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role_id TEXT,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL,
    last_activity_at TEXT,
    absolute_expires_at TEXT,
    idle_expires_at TEXT,
    remember_me INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_auth_sessions_token ON auth_sessions(token_hash);
