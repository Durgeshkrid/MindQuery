"""Server-side administration. Run from the backend directory:

  python -m access.cli grant-admin <tenant_id> <user_email>
  python -m access.cli check-connections
"""
import os
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

from access.guard import AccessStore, is_state_database
from store import Store
from tenant_store import TenantStore

ROOT = Path(__file__).resolve().parents[2]


def main(argv):
    state = Path(os.getenv("QUERYMIND_STATE", str(ROOT / "querymind-state.db")))
    if not state.is_file():
        sys.exit(f"State database not found: {state}")
    store = Store(state)
    repo = TenantStore(store)
    if len(argv) == 3 and argv[0] == "grant-admin":
        tid, email = argv[1], argv[2].strip().lower()
        user = next((u for u in repo.all(tid, "users") if u.get("email", "").lower() == email), None)
        if not user:
            sys.exit("No user with that email in this tenant.")
        AccessStore(store).initialize()
        AccessStore(store).grant(tid, user["id"])
        print(f"{email} is now an administrator of {tid}.")
    elif argv == ["check-connections"]:
        records = [(t["id"], c) for t in repo.tenants() for c in repo.all(t["id"], "connections")]
        records += [("legacy", c) for c in store.all("connections")]
        bad = 0
        for tid, c in records:
            url = make_url(c["url"])
            if url.get_backend_name() == "sqlite" and url.database and is_state_database(url.database, state):
                bad += 1
                print(f"UNSAFE: tenant={tid} connection={c['id']} points at the state database")
        print(f"Checked {len(records)} connections, {bad} unsafe.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
