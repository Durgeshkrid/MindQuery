from uuid import uuid4

import pytest
from fastapi import HTTPException

import main
from access import domains, enforce, role_scope
from auth_service import AuthStore
from tenant_store import TenantStore
from test_app import client


@pytest.fixture
def ask(client):
    repo, tid = TenantStore(main.store), uuid4().hex
    repo.put_tenant(tid, {"name": "T", "status": "active", "active_connection_id": "c"})
    for key, name, description in (("ar", "AR", "Receivable, customer"), ("ap", "AP", "Payable, supplier, vendor")):
        repo.put(tid, "objects", "o" + key, {"connection_id": "c", "name": key + "_invoices", "kind": "table",
                 "columns": [{"name": "amount", "included": True}]})
        repo.put(tid, "roles", "r" + key, {"name": name, "description": description, "programs": ["chat"],
                 "objects": {"o" + key: ["amount"]}})
    repo.put(tid, "users", "both", {"status": "active", "role_ids": ["rar", "rap"]})
    repo.put(tid, "users", "only_ar", {"status": "active", "role_ids": ["rar"]})
    domains.sync_tenant(main.store, tid)

    def run(question, user="only_ar", role="rar"):
        auth = AuthStore(main.store)
        token = auth.create_session(tid, user)
        auth.select_role(auth.session(token)["id"], "rar")
        enforce.open_context(main.store, auth.session(token), tid, role)
        try:
            role_scope.check_role_topic(question)
            return True
        except HTTPException as error:
            assert error.status_code == 403
            return False
        finally:
            enforce.close()

    return run


@pytest.mark.parametrize("question", ["Total payable amount", "Show supplier invoices", "AP amount by month",
                                      "Compare receivables with payables"])
def test_ar_role_refuses_ap_questions(ask, question):
    assert not ask(question)
    assert not ask(question, user="both")


@pytest.mark.parametrize("question", ["Total receivable amount", "Total amount", "Only for last month"])
def test_ar_role_answers_its_own(ask, question):
    assert ask(question)


def test_other_role_or_all_roles_answers_ap(ask):
    assert ask("Total payable amount", user="both", role="rap")
    assert ask("Total payable amount", user="both", role="*")
    assert not ask("Total payable amount", role="*")
