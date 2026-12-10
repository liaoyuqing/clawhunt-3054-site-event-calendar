"""Single-tenant deployments: no org_id/site_id anywhere means no tenant filter, not a 422."""

from __future__ import annotations

from tests.conftest import MONTH


def test_list_without_tenant_parameters_defaults_to_the_current_month(make_client, seed):
    seed(day=3, hour=9)
    client = make_client(None)  # deployment has no SITE_ORG_ID / SITE_SITE_ID either
    body = client.get("/api/site/events", params={"view": "list"}).json()
    assert body["page"]["month"] == MONTH
    assert body["page"]["total"] == 1


def test_calendar_without_tenant_parameters_defaults_to_the_current_month(make_client, seed):
    seed(day=3, hour=9)
    client = make_client(None)
    body = client.get("/api/site/events").json()
    assert body["month"] == MONTH
    assert body["total"] == 1


def test_half_a_tenant_pair_is_still_rejected(make_client, seed):
    from tests.conftest import ORG

    seed(day=3, hour=9)
    client = make_client(None)
    response = client.get("/api/site/events", params={"view": "list", "org_id": str(ORG)})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_parameter"
