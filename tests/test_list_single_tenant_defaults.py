"""Deployment with no SITE_ORG_ID / SITE_SITE_ID: reads are denied unless explicitly opted in."""

from __future__ import annotations

from tests.conftest import MONTH, ORG, OTHER_ORG, OTHER_SITE, SITE


def test_list_without_tenant_parameters_is_empty_by_default(make_client, seed):
    """Deny by default: a bare request answers 200 but must not expose any tenant's rows."""
    seed(day=3, hour=9, title="本租户活动")
    seed(day=4, hour=9, org_id=OTHER_ORG, site_id=OTHER_SITE, title="别的租户活动")
    client = make_client(None)  # no SITE_ORG_ID / SITE_SITE_ID, opt-in not set
    body = client.get("/api/site/events", params={"view": "list"}).json()
    assert body["items"] == []
    assert body["page"]["total"] == 0
    assert body["page"]["month"] == MONTH
    calendar = client.get("/api/site/events").json()
    assert calendar["dates"] == {}
    assert calendar["total"] == 0
    assert calendar["month"] == MONTH


def test_explicit_opt_in_reads_every_row_of_the_month(make_client, seed):
    """SITE_SINGLE_TENANT_READS=true restores the previous no-filter behaviour for single-tenant installs."""
    for day in (3, 4, 5, 6):
        seed(day=day, hour=9)
    client = make_client(None, single_tenant_reads=True)
    body = client.get("/api/site/events", params={"view": "list"}).json()
    assert body["page"]["total"] == 4
    assert body["page"]["month"] == MONTH
    assert len(body["items"]) == 4


def test_half_a_tenant_pair_is_still_rejected(make_client, seed):
    """The opt-in never relaxes the pairing rule: one id alone stays a 422."""
    seed(day=3, hour=9)
    client = make_client(None)
    response = client.get("/api/site/events", params={"view": "list", "org_id": str(ORG)})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_parameter"


def test_a_pair_that_disagrees_with_the_configuration_is_403(make_client, seed):
    """A configured deployment ignores the opt-in and still refuses a foreign pair with tenant_mismatch."""
    seed(day=3, hour=9)
    client = make_client((str(ORG), str(SITE)), single_tenant_reads=True)
    response = client.get("/api/site/events", params={"view": "list", "org_id": str(OTHER_ORG), "site_id": str(SITE)})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "tenant_mismatch"
