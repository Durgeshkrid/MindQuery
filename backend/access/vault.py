"""Encrypt connection URLs that carry a password.

Key: QUERYMIND_SECRET_KEY (environment or .env). To rotate, put the new key
first, comma separated, then run `python -m access.vault encrypt`.
"""
import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy.engine import make_url

PREFIX = "enc:v1:"


def _cipher():
    keys = [k.strip() for k in os.getenv("QUERYMIND_SECRET_KEY", "").split(",") if k.strip()]
    if not keys:
        raise RuntimeError("Set QUERYMIND_SECRET_KEY before saving or reading database passwords.")
    try:
        return MultiFernet([Fernet(k) for k in keys])
    except ValueError:
        raise RuntimeError("QUERYMIND_SECRET_KEY is not a valid key.") from None


def seal(kind, data):
    """Return the form to store. The caller's dictionary is not changed."""
    url = data.get("url") if kind == "connections" and isinstance(data, dict) else None
    if not url or url.startswith(PREFIX) or make_url(url).password is None:
        return data
    return {**data, "url": PREFIX + _cipher().encrypt(url.encode()).decode()}


def open_record(kind, data):
    url = data.get("url") if kind == "connections" and isinstance(data, dict) else None
    if not url or not url.startswith(PREFIX):
        return data
    try:
        return {**data, "url": _cipher().decrypt(url[len(PREFIX):].encode()).decode()}
    except InvalidToken:
        raise RuntimeError("A connection cannot be decrypted with the configured QUERYMIND_SECRET_KEY.") from None


def encrypt_all(store):
    """Encrypt plain records and re-encrypt others with the first key."""
    from tenant_store import TenantStore
    repo = TenantStore(store)
    _cipher()
    count = 0
    for tenant in repo.tenants():
        for record in repo.all(tenant["id"], "connections"):
            repo.put(tenant["id"], "connections", record["id"], record)
            count += 1
    for record in store.all("connections"):
        store.put("connections", record["id"], {k: v for k, v in record.items() if k != "id"})
        count += 1
    # Overwrite freed pages so old plain text does not stay in the file.
    import sqlite3
    conn = sqlite3.connect(store.path, isolation_level=None)
    try:
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return count


def main(argv):
    if argv != ["encrypt"]:
        sys.exit("Usage: python -m access.vault encrypt")
    import auth_service  # loads .env
    from store import Store
    root = Path(__file__).resolve().parents[2]
    state = Path(os.getenv("QUERYMIND_STATE") or root / "querymind-state.db")
    if not state.is_file():
        sys.exit(f"State database not found: {state}")
    print(f"Processed {encrypt_all(Store(state))} connections.")


if __name__ == "__main__":
    main(sys.argv[1:])
