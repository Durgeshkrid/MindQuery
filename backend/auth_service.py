"""Tenant-scoped passwordless authentication for QueryMind workspaces."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
import os
import re
import secrets
import urllib.request
import urllib.error
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

def load_project_env():
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"").strip("'")
        if key:
            os.environ.setdefault(key, value)

load_project_env()

# In production set QUERYMIND_AUTH_SECRET to a long random value. The ephemeral
# fallback is intentionally process-local for local development only.
_AUTH_SECRET = os.getenv("QUERYMIND_AUTH_SECRET") or secrets.token_urlsafe(48)
OTP_TTL_SECONDS = int(os.getenv("QUERYMIND_OTP_TTL_SECONDS", "300"))
OTP_MAX_ATTEMPTS = int(os.getenv("QUERYMIND_OTP_MAX_ATTEMPTS", "5"))
SESSION_TTL_SECONDS = int(os.getenv("QUERYMIND_SESSION_TTL_SECONDS", "28800"))


def now():
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat()


def parse_time(value):
    return datetime.fromisoformat(value)


def token_hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def otp_hash(challenge_id: str, otp: str) -> str:
    return hmac.new(_AUTH_SECRET.encode(), f"{challenge_id}:{otp}".encode(), "sha256").hexdigest()


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise HTTPException(422, "Enter a valid email address.")
    return value


def normalize_mobile(value: str) -> str:
    value = re.sub(r"[\s().-]", "", value.strip())
    if not re.fullmatch(r"\+[1-9]\d{7,14}", value):
        raise HTTPException(422, "Enter a valid mobile number with country code, for example +971501234567.")
    return value


def mask_destination(method: str, destination: str) -> str:
    if method == "email":
        name, domain = destination.split("@", 1)
        return (name[:1] + "***" if name else "***") + "@" + domain
    return destination[:3] + "***" + destination[-2:]


class RequestOtp(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=120)
    method: str
    email: str | None = None
    mobile: str | None = None

    @field_validator("method")
    @classmethod
    def valid_method(cls, value):
        if value not in {"email", "mobile"}:
            raise ValueError("Choose email or mobile login.")
        return value


class VerifyOtp(BaseModel):
    challenge_id: str
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    remember_me: bool = False


class SelectRole(BaseModel):
    role_id: str = Field(min_length=1, max_length=120)


class UserInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    mobile: str = Field(min_length=8, max_length=20)
    status: str = "active"
    role_ids: list[str] = Field(default_factory=list)

    @field_validator("status")
    @classmethod
    def valid_status(cls, value):
        value = value.lower().strip()
        if value not in {"active", "inactive", "blocked"}:
            raise ValueError("Status must be active, inactive or blocked.")
        return value


class AuthStore:
    def __init__(self, store):
        self.store = store

    def initialize(self):
        from pathlib import Path
        migration = (Path(__file__).parent / "migrations" / "004_authentication.sql").read_text(encoding="utf-8")
        with self.store.connect() as c:
            c.executescript(migration)
            columns = {row[1] for row in c.execute("PRAGMA table_info(auth_sessions)").fetchall()}
            for name, definition in (
                ("last_activity_at", "TEXT"),
                ("absolute_expires_at", "TEXT"),
                ("idle_expires_at", "TEXT"),
                ("remember_me", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if name not in columns:
                    c.execute(f"ALTER TABLE auth_sessions ADD COLUMN {name} {definition}")
            c.execute("""UPDATE auth_sessions
                SET absolute_expires_at=COALESCE(absolute_expires_at, expires_at),
                    idle_expires_at=COALESCE(idle_expires_at, expires_at),
                    last_activity_at=COALESCE(last_activity_at, created_at)
                """)
            session_migration = (Path(__file__).parent / "migrations" / "005_tenant_sessions.sql").read_text(encoding="utf-8")
            c.executescript(session_migration)

    def recent_challenge_count(self, tenant_id, user_id, minutes=10):
        cutoff = iso(now() - timedelta(minutes=minutes))
        with self.store.connect() as c:
            row = c.execute("SELECT COUNT(*) FROM auth_challenges WHERE tenant_id=? AND user_id=? AND created_at>=?",
                            (tenant_id, user_id, cutoff)).fetchone()
        return int(row[0] or 0)

    def create_challenge(self, tenant_id, user_id, method, destination, otp):
        challenge_id = str(uuid4())
        created = now()
        with self.store.connect() as c:
            c.execute("UPDATE auth_challenges SET consumed_at=? WHERE tenant_id=? AND user_id=? AND consumed_at IS NULL",
                      (iso(created), tenant_id, user_id))
            c.execute("INSERT INTO auth_challenges VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (challenge_id, tenant_id, user_id, method, destination,
                       otp_hash(challenge_id, otp), iso(created + timedelta(seconds=OTP_TTL_SECONDS)),
                       0, None, iso(created)))
        return challenge_id

    def challenge(self, challenge_id):
        with self.store.connect() as c:
            row = c.execute("SELECT * FROM auth_challenges WHERE id=?", (challenge_id,)).fetchone()
        if not row:
            return None
        keys = ["id", "tenant_id", "user_id", "method", "destination", "otp_hash", "expires_at", "attempts", "consumed_at", "created_at"]
        return dict(zip(keys, row))

    def increment_attempt(self, challenge_id):
        with self.store.connect() as c:
            c.execute("UPDATE auth_challenges SET attempts=attempts+1 WHERE id=?", (challenge_id,))

    def consume_challenge(self, challenge_id):
        with self.store.connect() as c:
            c.execute("UPDATE auth_challenges SET consumed_at=? WHERE id=? AND consumed_at IS NULL", (iso(now()), challenge_id))

    @staticmethod
    def tenant_session_config(tenant):
        config = tenant.get("session_config") or {}
        return {
            "session_timeout_minutes": int(config.get("session_timeout_minutes", 480)),
            "idle_timeout_minutes": int(config.get("idle_timeout_minutes", 30)),
            "max_concurrent_sessions": int(config.get("max_concurrent_sessions", 5)),
            "remember_me_enabled": bool(config.get("remember_me_enabled", False)),
            "session_enabled": bool(config.get("session_enabled", True)),
        }

    def create_session(self, tenant_id, user_id, tenant=None, remember_me=False):
        tenant = tenant or {"id": tenant_id}
        cfg = self.tenant_session_config(tenant)
        if not cfg["session_enabled"]:
            raise HTTPException(403, "Workspace sessions are currently disabled for this tenant.")
        if remember_me and not cfg["remember_me_enabled"]:
            remember_me = False
        if min(cfg["session_timeout_minutes"], cfg["idle_timeout_minutes"],
               cfg["max_concurrent_sessions"]) < 1:
            raise HTTPException(400, "Tenant session configuration is invalid.")
        raw = secrets.token_urlsafe(48)
        sid = str(uuid4())
        created = now()
        absolute = created + timedelta(minutes=cfg["session_timeout_minutes"])
        idle = min(absolute, created + timedelta(minutes=cfg["idle_timeout_minutes"]))
        with self.store.connect() as c:
            c.execute("""UPDATE auth_sessions SET revoked_at=?
                WHERE tenant_id=? AND user_id=? AND revoked_at IS NULL
                AND (absolute_expires_at<=? OR idle_expires_at<=?)""",
                (iso(created), tenant_id, user_id, iso(created), iso(created)))
            active = c.execute("""SELECT id FROM auth_sessions
                WHERE tenant_id=? AND user_id=? AND revoked_at IS NULL
                AND absolute_expires_at>? AND idle_expires_at>?
                ORDER BY created_at""", (tenant_id, user_id, iso(created), iso(created))).fetchall()
            excess = max(0, len(active) - cfg["max_concurrent_sessions"] + 1)
            for row in active[:excess]:
                c.execute("UPDATE auth_sessions SET revoked_at=? WHERE id=?", (iso(created), row[0]))
            c.execute("""INSERT INTO auth_sessions
                (id,token_hash,tenant_id,user_id,role_id,expires_at,revoked_at,created_at,
                 last_activity_at,absolute_expires_at,idle_expires_at,remember_me)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid, token_hash(raw), tenant_id, user_id, None, iso(absolute), None, iso(created),
                 iso(created), iso(absolute), iso(idle), int(remember_me)))
        return raw

    def session(self, raw, meaningful_activity=False):
        if not raw:
            return None
        stamp = now()
        with self.store.connect() as c:
            row = c.execute("""SELECT id,tenant_id,user_id,role_id,created_at,last_activity_at,
                absolute_expires_at,idle_expires_at,revoked_at,remember_me
                FROM auth_sessions WHERE token_hash=?""", (token_hash(raw),)).fetchone()
            if not row:
                return None
            keys = ["id","tenant_id","user_id","role_id","created_at","last_activity_at",
                    "absolute_expires_at","idle_expires_at","revoked_at","remember_me"]
            session = dict(zip(keys, row))
            if session["revoked_at"] or parse_time(session["absolute_expires_at"]) <= stamp or parse_time(session["idle_expires_at"]) <= stamp:
                c.execute("UPDATE auth_sessions SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                          (iso(stamp), session["id"]))
                return None
            # Tenant policy is loaded from the persisted tenant record, never request input.
            from tenant_store import TenantStore
            tenant = TenantStore(self.store).tenant(session["tenant_id"]) or {}
            cfg = self.tenant_session_config(tenant)
            if not cfg["session_enabled"] or tenant.get("status", "active") != "active":
                c.execute("UPDATE auth_sessions SET revoked_at=? WHERE id=?", (iso(stamp), session["id"]))
                return None
            if meaningful_activity:
                # Activity can move the idle deadline, never the absolute deadline.
                idle = min(parse_time(session["absolute_expires_at"]),
                           stamp + timedelta(minutes=cfg["idle_timeout_minutes"]))
                c.execute("UPDATE auth_sessions SET last_activity_at=?,idle_expires_at=? WHERE id=?",
                          (iso(stamp), iso(idle), session["id"]))
                session["last_activity_at"] = iso(stamp)
                session["idle_expires_at"] = iso(idle)
            session["expires_at"] = session["absolute_expires_at"]
            return session

    def select_role(self, session_id, role_id):
        with self.store.connect() as c:
            c.execute("UPDATE auth_sessions SET role_id=? WHERE id=? AND revoked_at IS NULL", (role_id, session_id))

    def revoke(self, raw):
        with self.store.connect() as c:
            c.execute("UPDATE auth_sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
                      (iso(now()), token_hash(raw)))

    def audit(self, tenant_id, user_id, event, method=None):
        audit_id = str(uuid4())
        payload = {"event": event, "user_id": user_id, "method": method, "timestamp": iso(now())}
        with self.store.connect() as c:
            c.execute("INSERT INTO tenant_records VALUES (?,?,?,?)",
                      (tenant_id, "auth_logs", audit_id, json.dumps(payload)))


def send_email_sendgrid(destination: str, otp: str):
    api_key = os.getenv("SENDGRID_API_KEY")
    sender = os.getenv("SENDGRID_FROM_EMAIL")
    if not api_key or not sender:
        raise RuntimeError("Email OTP delivery is not configured. Set SENDGRID_API_KEY and SENDGRID_FROM_EMAIL.")
    payload = {"personalizations": [{"to": [{"email": destination}]}],
               "from": {"email": sender}, "subject": "Your QueryMind workspace verification code",
               "content": [{"type": "text/plain", "value": f"Your QueryMind verification code is {otp}. It expires in 5 minutes. If you did not request this code, ignore this email."}]}
    req = urllib.request.Request("https://api.sendgrid.com/v3/mail/send", data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            if response.status not in (200, 202):
                raise RuntimeError("SendGrid did not accept the message.")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            detail = ""
        message = f"SendGrid delivery failed (HTTP {exc.code})"
        if detail:
            message += f": {detail}"
        raise RuntimeError(message) from exc


def send_sms_configurable(destination: str, otp: str):
    endpoint = os.getenv("QUERYMIND_SMS_ENDPOINT")
    if not endpoint:
        raise RuntimeError("SMS delivery is not configured. Set QUERYMIND_SMS_ENDPOINT and provider credentials.")
    if not endpoint.startswith("https://") and not endpoint.startswith("http://127.0.0.1") and not endpoint.startswith("http://localhost"):
        raise RuntimeError("Configure the SMS provider endpoint using HTTPS.")
    token = os.getenv("QUERYMIND_SMS_API_TOKEN", "")
    payload = {"to": destination, "message": f"Your QueryMind verification code is {otp}. It expires in 5 minutes.",
               "template": os.getenv("QUERYMIND_SMS_TEMPLATE", "")}
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            if response.status < 200 or response.status >= 300:
                raise RuntimeError("SMS provider did not accept the message.")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"SMS provider delivery failed (HTTP {exc.code}).") from exc


def make_auth_router(get_store):
    router = APIRouter(prefix="/v2/auth", tags=["workspace-authentication"])

    def repo():
        from tenant_store import TenantStore
        return TenantStore(get_store())

    def auth_store():
        return AuthStore(get_store())

    def current_session(authorization: str | None, meaningful_activity=False):
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Authentication required.")
        session = auth_store().session(authorization.split(" ", 1)[1].strip(), meaningful_activity=meaningful_activity)
        if not session:
            raise HTTPException(401, "Your session has expired. Please log in again.")
        return session

    @router.post("/request-otp")
    def request_otp(req: RequestOtp):
        tid = req.tenant_id.strip()
        tenant = repo().tenant(tid)
        if not tenant or tenant.get("status") != "active":
            raise HTTPException(401, "Unable to verify these details. Check your Tenant ID and registered contact.")
        if req.method == "email":
            if not req.email:
                raise HTTPException(422, "Email address is required.")
            destination = normalize_email(req.email)
            user = next((u for u in repo().all(tid, "users") if (u.get("email") or "").strip().lower() == destination), None)
        else:
            if not req.mobile:
                raise HTTPException(422, "Mobile number is required.")
            destination = normalize_mobile(req.mobile)
            user = next((u for u in repo().all(tid, "users") if re.sub(r"[\s().-]", "", u.get("mobile", "")) == destination), None)
        if not user or user.get("status", "active") != "active":
            raise HTTPException(401, "Unable to verify these details. Check your Tenant ID and registered contact.")
        role_ids = user.get("role_ids", [])
        valid_roles = [rid for rid in role_ids if repo().get(tid, "roles", rid)]
        if not valid_roles:
            raise HTTPException(403, "Your account does not have an assigned workspace role. Contact your administrator.")
        if req.method == "email" and os.getenv("QUERYMIND_DISABLE_EMAIL_OTP", "").strip().lower() in {"1", "true", "yes"}:
            auth = auth_store()
            session_token = auth.create_session(tid, user["id"], tenant, False)
            roles = [{"id": r["id"], "name": r["name"], "description": r.get("description", ""),
                      "programs": r.get("programs", [])}
                     for rid in role_ids if (r := repo().get(tid, "roles", rid))]
            auth.audit(tid, user["id"], "validated_without_otp", "email")
            cfg = auth.tenant_session_config(tenant)
            return {"validated": True, "session_token": session_token, "token_type": "bearer",
                    "expires_in": cfg["session_timeout_minutes"] * 60, "session_config": cfg,
                    "remember_me": False, "user": {"id": user["id"], "name": user["name"]},
                    "tenant_id": tid, "roles": roles,
                    "destination": mask_destination("email", destination)}
        auth = auth_store()
        if auth.recent_challenge_count(tid, user["id"], 10) >= 5:
            raise HTTPException(429, "Too many verification codes requested. Please wait and try again later.")
        otp = f"{secrets.randbelow(1_000_000):06d}"
        challenge_id = auth.create_challenge(tid, user["id"], req.method, destination, otp)
        try:
            if req.method == "email":
                send_email_sendgrid(destination, otp)
            else:
                send_sms_configurable(destination, otp)
        except Exception as exc:
            auth.consume_challenge(challenge_id)
            auth.audit(tid, user["id"], "otp_delivery_failed", req.method)
            raise HTTPException(503, str(exc))
        auth.audit(tid, user["id"], "otp_requested", req.method)
        return {"challenge_id": challenge_id, "delivery_method": req.method,
                "destination": mask_destination(req.method, destination), "expires_in": OTP_TTL_SECONDS}

    @router.post("/verify-otp")
    def verify_otp(req: VerifyOtp):
        auth = auth_store()
        challenge = auth.challenge(req.challenge_id)
        if not challenge or challenge["consumed_at"]:
            raise HTTPException(400, "This verification code is no longer valid. Request a new code.")
        if parse_time(challenge["expires_at"]) <= now():
            auth.consume_challenge(req.challenge_id)
            raise HTTPException(400, "Your verification code has expired. Request a new code.")
        if challenge["attempts"] >= OTP_MAX_ATTEMPTS:
            auth.consume_challenge(req.challenge_id)
            raise HTTPException(429, "Maximum verification attempts reached. Restart login.")
        if not hmac.compare_digest(challenge["otp_hash"], otp_hash(req.challenge_id, req.otp)):
            auth.increment_attempt(req.challenge_id)
            auth.audit(challenge["tenant_id"], challenge["user_id"], "otp_verification_failed", challenge["method"])
            remaining = max(0, OTP_MAX_ATTEMPTS - challenge["attempts"] - 1)
            raise HTTPException(400, f"Incorrect verification code. {remaining} attempts remaining.")
        auth.consume_challenge(req.challenge_id)
        auth.audit(challenge["tenant_id"], challenge["user_id"], "otp_verified", challenge["method"])
        tenant = repo().tenant(challenge["tenant_id"])
        session_token = auth.create_session(challenge["tenant_id"], challenge["user_id"], tenant, req.remember_me)
        user = repo().get(challenge["tenant_id"], "users", challenge["user_id"])
        roles = [repo().get(challenge["tenant_id"], "roles", rid) for rid in user.get("role_ids", [])]
        roles = [{"id": r["id"], "name": r["name"], "description": r.get("description", ""),
                  "programs": r.get("programs", [])} for r in roles if r]
        cfg = auth.tenant_session_config(tenant)
        return {"session_token": session_token, "token_type": "bearer",
                "expires_in": cfg["session_timeout_minutes"] * 60,
                "session_config": cfg, "remember_me": bool(req.remember_me and cfg["remember_me_enabled"]), "user": {"id": user["id"], "name": user["name"]}, "tenant_id": challenge["tenant_id"], "roles": roles}

    @router.post("/select-role")
    def select_role(req: SelectRole, authorization: str | None = Header(default=None)):
        session = current_session(authorization, meaningful_activity=True)
        user = repo().get(session["tenant_id"], "users", session["user_id"])
        if not user or user.get("status", "active") != "active" or req.role_id not in user.get("role_ids", []):
            raise HTTPException(403, "You are not authorized for this workspace role.")
        role = repo().get(session["tenant_id"], "roles", req.role_id)
        if not role:
            raise HTTPException(403, "The selected role is no longer available.")
        auth_store().select_role(session["id"], req.role_id)
        auth_store().audit(session["tenant_id"], session["user_id"], "role_selected")
        return {"authenticated": True, "tenant_id": session["tenant_id"], "user_id": session["user_id"],
                "role": {"id": role["id"], "name": role["name"], "programs": role.get("programs", [])}}

    @router.get("/me")
    def me(authorization: str | None = Header(default=None)):
        session = current_session(authorization)
        user = repo().get(session["tenant_id"], "users", session["user_id"])
        if not user:
            raise HTTPException(401, "User account is no longer available.")
        roles = [repo().get(session["tenant_id"], "roles", rid) for rid in user.get("role_ids", [])]
        return {"tenant_id": session["tenant_id"], "user": {"id": user["id"], "name": user["name"]},
                "selected_role_id": session["role_id"],
                "roles": [{"id": r["id"], "name": r["name"], "programs": r.get("programs", [])} for r in roles if r]}

    @router.post("/logout")
    def logout(authorization: str | None = Header(default=None)):
        session = current_session(authorization)
        auth_store().revoke(authorization.split(" ", 1)[1].strip())
        auth_store().audit(session["tenant_id"], session["user_id"], "logout")
        return {"logged_out": True}

    return router
