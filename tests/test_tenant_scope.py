"""Tenant scope: the website API only ever serves the tenant its deployment is configured for.

Contract (see `app/main.py` resolve_tenant / resolve_tenant_optional):
  * no org_id/site_id query parameter  -> use the configured tenant (SITE_ORG_ID / SITE_SITE_ID)
  * parameter present but different    -> 403 tenant_mismatch, never a cross-tenant read
  * no parameter and no configuration  -> 200 with an empty page, unless SITE_SINGLE_TENANT_READS=true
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
    """A different org_id / site_id pair is refused instead of being honoured."""
    seed(day=5, title="本租户活动")
    other_org = client.get(
        "/api/site/events", params={**month_only, "org_id": str(OTHER_ORG), "site_id": str(SITE)}
    )
    assert other_org.status_code == 403, other_org.text
    assert other_org.json()["error"]["code"] == "tenant_mismatch"
    other_site = client.get(
        "/api/site/events", params={**month_only, "org_id": str(ORG), "site_id": str(OTHER_SITE)}
    )
    assert other_site.status_code == 403, other_site.text
    assert other_site.json()["error"]["code"] == "tenant_mismatch"


def test_missing_tenant_configuration_denies_reads_unless_opted_in(make_client, seed):
    """Nothing configured and nothing requested: deny by default; SITE_SINGLE_TENANT_READS=true opts in."""
    seed(day=5, title="本租户活动")
    seed(day=5, hour=11, org_id=OTHER_ORG, site_id=OTHER_SITE, title="别的租户活动")
    with make_client((None, None)) as bare:
        resp = bare.get("/api/site/events", params={**month_only, "view": "list"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["items"] == []
        assert resp.json()["page"]["total"] == 0
    with make_client((None, None), single_tenant_reads=True) as opted_in:
        resp = opted_in.get("/api/site/events", params={**month_only, "view": "list"})
        assert resp.status_code == 200, resp.text
        assert [item["title"] for item in resp.json()["items"]] == ["本租户活动", "别的租户活动"]


def test_explicit_matching_parameters_still_work(client, seed):
    """Passing the configured pair explicitly (legacy callers) keeps working."""
    seed(day=5, title="本租户活动")
    resp = client.get("/api/site/events", params={**month_only, "org_id": str(ORG), "site_id": str(SITE), "view": "list"})
    assert resp.status_code == 200, resp.text
    assert [item["title"] for item in resp.json()["items"]] == ["本租户活动"]


def test_partial_configuration_still_uses_the_explicit_value(make_client, seed):
    """Configuration may pin only one id; the request still has to carry the whole pair."""
    seed(day=5, title="本租户活动")
    with make_client((str(ORG), None)) as partial:
        # Nothing requested: the pinned org still filters, the unpinned site is left open.
        missing = partial.get("/api/site/events", params={**month_only, "view": "list"})
        assert missing.status_code == 200, missing.text
        assert [item["title"] for item in missing.json()["items"]] == ["本租户活动"]
        half = partial.get("/api/site/events", params={**month_only, "site_id": str(SITE), "view": "list"})
        assert half.status_code == 422
        assert half.json()["error"]["code"] == "invalid_parameter"
        ok = partial.get(
            "/api/site/events",
            params={**month_only, "org_id": str(ORG), "site_id": str(SITE), "view": "list"},
        )
        assert ok.status_code == 200, ok.text


def test_half_a_tenant_pair_is_422(client, seed):
    """Only org_id or only site_id is a client bug: 422 invalid_parameter, never a 200 from a guess."""
    seed(day=5, title="本租户活动")
    only_org = client.get("/api/site/events", params={**month_only, "org_id": str(ORG)})
    assert only_org.status_code == 422, only_org.text
    assert only_org.json()["error"]["code"] == "invalid_parameter"
    assert "together" in only_org.json()["error"]["message"]
    only_site = client.get("/api/site/events", params={**month_only, "site_id": str(SITE)})
    assert only_site.status_code == 422, only_site.text
    assert only_site.json()["error"]["code"] == "invalid_parameter"


def test_detail_tenant_parameters_are_optional(client):
    """The detail route accepts the same optional pair, but omitting it still uses the configured tenant."""
    from app.main import app

    params = app.openapi()["paths"]["/api/site/events/{event_pk}"]["get"]["parameters"]
    assert [(p["name"], p["required"]) for p in params] == [("event_pk", True), ("org_id", False), ("site_id", False)]
