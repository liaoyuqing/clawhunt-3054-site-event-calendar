"""Tenant scope: the website API only ever serves the tenant its deployment is configured for.

Contract (see `app/main.py` resolve_tenant):
  * no org_id/site_id query parameter  -> use the configured tenant (SITE_ORG_ID / SITE_SITE_ID)
  * parameter present but different    -> 403 tenant_mismatch, never a cross-tenant read
  * no parameter and no configuration  -> 422 tenant_required
"""

from __future__ import annotations

from tests.conftest import MONTH, ORG, OTHER_ORG, OTHER_SITE, SITE

month_only = {"month": MONTH}


def test_omitted_tenant_parameters_use_the_configured_tenant(client, seed):
    """No org_id / site_id on the query string: the configured tenant is used and only its rows return."""
    seed(day=5, title="本租户活动")
    seed(day=6, title="别的空间", site_id=OTHER_SITE)
    seed(day=7, title="别的租户", org_id=OTHER_ORG)
    resp = client.get("/api/site/events", params={**month_only, "view": "list"})
    assert resp.status_code == 200, resp.text
    assert [item["title"] for item in resp.json()["items"]] == ["本租户活动"]
    assert resp.json()["page"]["total"] == 1


def test_tenant_mismatch_is_403(client, seed):
    """A different org_id or site_id is refused instead of being honoured."""
    seed(day=5, title="本租户活动")
    other_org = client.get("/api/site/events", params={**month_only, "org_id": str(OTHER_ORG)})
    assert other_org.status_code == 403, other_org.text
    assert other_org.json()["error"]["code"] == "tenant_mismatch"
    other_site = client.get("/api/site/events", params={**month_only, "site_id": str(OTHER_SITE)})
    assert other_site.status_code == 403, other_site.text
    assert other_site.json()["error"]["code"] == "tenant_mismatch"


def test_missing_tenant_configuration_is_422(make_client, seed):
    """An unconfigured deployment cannot guess a tenant: 422 tenant_required, nothing leaks."""
    seed(day=5)
    with make_client((None, None)) as bare:
        resp = bare.get("/api/site/events", params=month_only)
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "tenant_required"


def test_explicit_matching_parameters_still_work(client, seed):
    """Passing the configured pair explicitly (legacy callers) keeps working."""
    seed(day=5, title="本租户活动")
    resp = client.get("/api/site/events", params={**month_only, "org_id": str(ORG), "site_id": str(SITE), "view": "list"})
    assert resp.status_code == 200, resp.text
    assert [item["title"] for item in resp.json()["items"]] == ["本租户活动"]


def test_partial_configuration_still_uses_the_explicit_value(make_client, seed):
    """Configuration may pin only one id; the other still has to come from the request."""
    seed(day=5, title="本租户活动")
    with make_client((str(ORG), None)) as partial:
        missing = partial.get("/api/site/events", params=month_only)
        assert missing.status_code == 422
        assert missing.json()["error"]["code"] == "tenant_required"
        ok = partial.get("/api/site/events", params={**month_only, "site_id": str(SITE), "view": "list"})
        assert ok.status_code == 200, ok.text


def test_detail_is_not_scoped_by_query_parameters(client):
    """The detail route has no tenant parameters at all, so it cannot be pointed at another tenant."""
    from app.main import app

    params = app.openapi()["paths"]["/api/site/events/{event_pk}"]["get"]["parameters"]
    assert [p["name"] for p in params] == ["event_pk"]
