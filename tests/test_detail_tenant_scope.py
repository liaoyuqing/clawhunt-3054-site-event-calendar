"""Detail endpoint tenant scoping: a foreign row must be indistinguishable from a missing one."""

from __future__ import annotations

import uuid

from tests.conftest import ORG, OTHER_ORG, OTHER_SITE

DETAIL = "/api/site/events/{}"


def _missing_body() -> dict:
    return {"error": {"code": "event_not_found", "message": "event not found"}}


def test_member_only_row_of_the_configured_tenant_is_200(client, seed):
    from app.models import EventType

    row = seed(day=3, event_type=EventType.member_only, title="会员专场")
    resp = client.get(DETAIL.format(row.id))
    assert resp.status_code == 200, resp.text
    assert resp.json()["event_type"] == "member_only"
    assert resp.json()["title"] == "会员专场"


def test_foreign_tenant_row_is_404_not_403(client, seed):
    row = seed(day=4, org_id=OTHER_ORG, title="别的组织")
    resp = client.get(DETAIL.format(row.id))
    assert resp.status_code == 404
    assert resp.json() == _missing_body()
    # Same body as an id that never existed: no existence oracle for other tenants.
    assert resp.content == client.get(DETAIL.format(uuid.uuid4())).content


def test_explicit_foreign_tenant_parameter_is_404(client, seed):
    row = seed(day=5, title="本站活动")
    resp = client.get(DETAIL.format(row.id), params={"org_id": str(OTHER_ORG), "site_id": str(OTHER_SITE)})
    assert resp.status_code == 404
    assert resp.json() == _missing_body()


def test_detail_without_configuration_is_404_unless_opted_in(make_client, seed):
    """No deployment tenant and no query tenant: 404 by default, readable only with the opt-in."""
    row = seed(day=6, title="无配置站点")
    without = make_client(("", ""))
    assert without.get(DETAIL.format(row.id)).status_code == 404
    partial = without.get(DETAIL.format(row.id), params={"org_id": str(ORG)})
    assert partial.status_code == 422
    assert partial.json()["error"]["code"] == "invalid_parameter"
    opted_in = make_client(("", ""), single_tenant_reads=True)
    assert opted_in.get(DETAIL.format(row.id)).status_code == 200


def test_closed_door_and_random_ids_share_one_body(client, seed, db):
    from app.models import EventType

    door = seed(day=7, event_type=EventType.closed_door, title="闭门董事会")
    random_uuid = client.get(DETAIL.format(uuid.uuid4()))
    hexish = client.get(DETAIL.format("0f0f0f0f-1111-2222-3333-444444444444"))
    plain = client.get(DETAIL.format("not-a-uuid"))
    closed = client.get(DETAIL.format(door.id))
    assert {r.status_code for r in (random_uuid, hexish, plain, closed)} == {404}
    assert closed.content == random_uuid.content == hexish.content == plain.content
