"""OpenAPI contract: paths, parameters and documented response models."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app

REPO_ROOT = Path(__file__).resolve().parent.parent


def _schema() -> dict:
    return app.openapi()


def test_paths_are_documented():
    paths = _schema()["paths"]
    assert "/api/site/events" in paths
    assert "/api/site/events/{event_pk}" in paths
    assert list(paths["/api/site/events"]) == ["get"]


def test_list_operation_parameters():
    operation = _schema()["paths"]["/api/site/events"]["get"]
    assert operation["operationId"] == "list_site_events"
    names = [p["name"] for p in operation["parameters"]]
    assert names == [
        "org_id",
        "site_id",
        "month",
        "event_type",
        "industry_tag",
        "view",
        "page",
        "page_size",
    ]
    # The tenant ids are optional query parameters: the deployment pins the tenant through
    # SITE_ORG_ID / SITE_SITE_ID, so no request parameter is mandatory.
    required = {p["name"] for p in operation["parameters"] if p.get("required")}
    assert required == set()
    by_name = {p["name"]: p for p in operation["parameters"]}
    event_type_schema = by_name["event_type"]["schema"]["anyOf"][0]
    assert event_type_schema["type"] == "array"
    # `event_type` is documented as a plain string array: the route splits commas and rejects
    # anything outside the three stored values, so closed_door parses but never lists a row.
    assert event_type_schema["items"] == {"type": "string"}
    assert "public / member_only / closed_door" in by_name["event_type"]["description"]
    assert by_name["view"]["schema"]["enum"] == ["calendar", "list"]
    assert by_name["view"]["schema"]["default"] == "calendar"
    assert by_name["page_size"]["schema"]["default"] == 10
    assert by_name["month"]["schema"]["anyOf"][0]["type"] == "string"
    assert {"200", "403", "422"} <= set(operation["responses"])


def test_detail_operation_and_404():
    operation = _schema()["paths"]["/api/site/events/{event_pk}"]["get"]
    assert operation["operationId"] == "get_site_event"
    params = operation["parameters"]
    assert [p["name"] for p in params] == ["event_pk", "org_id", "site_id"]
    assert all(p["required"] is False for p in params[1:])
    assert {"404", "422"} <= set(operation["responses"])
    props = _schema()["components"]["schemas"]["EventDetailOut"]["properties"]
    assert list(props) == [
        "id",
        "title",
        "start_at",
        "end_at",
        "venue_name",
        "event_type",
        "summary",
        "industry_tags",
        "capacity_status",
        "signup_note",
        "mini_program_code_url",
        "mini_program_link",
    ]


def test_openapi_json_file_matches_app():
    """The committed docs/openapi.json is the live schema (regenerate with scripts/export_openapi.py)."""
    committed = json.loads((REPO_ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    live = _schema()
    assert committed["paths"].keys() == live["paths"].keys()
    assert committed["components"]["schemas"]["EventDetailOut"] == live["components"]["schemas"]["EventDetailOut"]
    assert json.dumps(committed, sort_keys=True) == json.dumps(live, sort_keys=True)
