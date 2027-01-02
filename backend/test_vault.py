import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from access import vault
from store import Store
from tenant_store import TenantStore

URL = "postgresql+psycopg://user:s3cretpass@db.internal:5432/erp"


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("QUERYMIND_SECRET_KEY", Fernet.generate_key().decode())
    store = Store(tmp_path / "state.db")
    with store.connect() as c:
        c.execute("create table if not exists tenants (id text primary key, data text not null)")
        c.execute("create table if not exists tenant_records (tenant_id text, kind text, id text, data text,"
                  " primary key (tenant_id, kind, id))")
    repo = TenantStore(store)
    repo.put_tenant("t", {"name": "T"})
    return store, repo


def on_disk(store):
    return open(store.path, "rb").read()


def test_password_is_encrypted_on_disk(state):
    store, repo = state
    repo.put("t", "connections", "c", {"name": "n", "url": URL})
    store.put("connections", "legacy", {"url": URL})
    assert b"s3cretpass" not in on_disk(store)
    assert repo.get("t", "connections", "c")["url"] == URL
    assert repo.all("t", "connections")[0]["url"] == URL
    assert store.get("connections", "legacy")["url"] == URL


def test_existing_plain_records_are_upgraded(state):
    store, repo = state
    with closing(sqlite3.connect(store.path)) as c, c:
        c.execute("insert into tenant_records values ('t','connections','c',?)", ('{"url": "%s"}' % URL,))
    assert b"s3cretpass" in on_disk(store)
    assert vault.encrypt_all(store) == 1
    assert b"s3cretpass" not in on_disk(store)
    assert repo.get("t", "connections", "c")["url"] == URL


def test_missing_or_wrong_key_fails_closed(state, monkeypatch):
    store, repo = state
    repo.put("t", "connections", "c", {"url": URL})
    monkeypatch.setenv("QUERYMIND_SECRET_KEY", Fernet.generate_key().decode())
    with pytest.raises(RuntimeError):
        repo.get("t", "connections", "c")
    monkeypatch.delenv("QUERYMIND_SECRET_KEY")
    with pytest.raises(RuntimeError):
        repo.put("t", "connections", "d", {"url": URL})
    repo.put("t", "connections", "file", {"url": "sqlite:///x.db"})
