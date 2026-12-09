from destinations import duplicate_matches
from destination_exchange import review_records


def test_duplicate_matches_normalizes_location_and_matches_provider_identity():
    records = [{"id": "a", "name": "Shop", "location": "Main  Street 1", "provider_ids": {"osm": "node/1"}}]
    candidate = {"id": "b", "name": "Another shop", "location": " main street 1 ", "provider_ids": {"osm": "node/1"}}
    assert duplicate_matches(candidate, records)[0]["reasons"] == ["location", "provider ID"]
    assert duplicate_matches(records[0], records) == []


def test_review_detects_provider_duplicates():
    class Repository:
        def list(self):
            return [{"id": "a", "name": "Old", "draft": True, "provider_ids": {"osm": "node/1"}}]
    result = review_records([{"id": "b", "name": "New", "draft": True, "provider_ids": {"osm": "node/1"}}], Repository())
    assert result[0].status == "potential_duplicate"
    assert "provider ID" in result[0].message
