"""LIKE metacharacters inside an industry tag must be escaped on both dialects (ESCAPE '\\')."""

from __future__ import annotations

from tests.conftest import MONTH

BASE = {"month": MONTH, "view": "list"}


def _tags(client, tag: str) -> list[str]:
    body = client.get("/api/site/events", params={**BASE, "industry_tag": tag}).json()
    return [item["title"] for item in body["items"]]


def test_percent_inside_a_tag_only_matches_that_tag(client, seed):
    seed(day=4, hour=9, industry_tags=["a%b"], title="tag-percent")
    seed(day=4, hour=10, industry_tags=["ab"], title="tag-plain")
    seed(day=4, hour=11, industry_tags=["a_b"], title="tag-underscore")
    assert _tags(client, "a%b") == ["tag-percent"]


def test_backslash_inside_a_tag_only_matches_that_tag(client, seed):
    """PostgreSQL treats \\ as the default LIKE escape, so a raw backslash would change the match."""
    seed(day=5, hour=9, industry_tags=["a\\b"], title="tag-backslash")
    seed(day=5, hour=10, industry_tags=["ab"], title="tag-plain")
    seed(day=5, hour=11, industry_tags=["ai"], title="tag-ai")
    assert _tags(client, "a\\b") == ["tag-backslash"]
    assert _tags(client, "ab") == ["tag-plain"]


def test_plain_tag_still_matches_exactly_one_row(client, seed):
    seed(day=6, hour=9, industry_tags=["ai"], title="tag-ai")
    seed(day=6, hour=10, industry_tags=["a%b"], title="tag-percent")
    seed(day=6, hour=11, industry_tags=["a_b"], title="tag-underscore")
    assert _tags(client, "ai") == ["tag-ai"]


def test_bare_wildcards_match_nothing(client, seed):
    seed(day=7, hour=9, industry_tags=["ai"], title="tag-ai")
    seed(day=7, hour=10, industry_tags=["a%b"], title="tag-percent")
    assert _tags(client, "%") == []
    assert _tags(client, "_") == []
