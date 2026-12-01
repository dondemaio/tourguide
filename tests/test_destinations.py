import pytest
import yaml

from destinations import YamlDestinationRepository, resolve_plan
from destination_exchange import review_import, commit_import, export_destinations


@pytest.fixture
def repository(tmp_path):
    return YamlDestinationRepository(tmp_path / "destinations.yaml")


def test_repository_roundtrip(repository):
    record = {"id": "a", "name": "Café", "location": "Example address", "opening_hours": [{"days": ["Mon"], "times": ["00:00-24:00"]}]}
    repository.add(record)
    assert repository.get("a") == record
    with pytest.raises(ValueError):
        repository.add(record)


def test_resolve_plan(repository):
    repository.add({"id": "a", "name": "Café", "location": "Example address", "opening_hours": [{"days": ["Mon"], "times": ["00:00-24:00"]}]})
    plan = {"stops": [{"destination_id": "a", "service_minutes": 20}]}
    resolved = resolve_plan(plan, repository)
    assert resolved["stops"][0]["name"] == "Café"
    assert resolved["stops"][0]["service_minutes"] == 20
    assert "service_minutes" not in repository.get("a")
    assert plan["stops"][0]["destination_id"] == "a"


def test_incomplete_record_cannot_be_planned(repository):
    repository.add({"id": "a", "name": "Café", "draft": True})
    with pytest.raises(ValueError, match="Draft destination"):
        resolve_plan({"stops": [{"destination_id": "a"}]}, repository)


def test_yaml_exchange_roundtrip(repository, tmp_path):
    record = {"id": "a", "name": "=Example", "draft": True, "opening_hours": [
        {"days": ["Mon"], "times": ["09:00-12:00"]}], "tags": ["test"]}
    repository.add(record)
    other = YamlDestinationRepository(tmp_path / "other.yaml")
    candidates = review_import(export_destinations(repository, "yaml"), "yaml", other)
    assert candidates[0].record == record
    assert commit_import(candidates, [0], other)[0].status == "added"
    assert other.get("a") == record


def test_review_and_selective_commit(repository):
    repository.add({"id": "a", "name": "Existing", "draft": True})
    records = [{"id": "a", "name": "Existing", "draft": True}, {"id": "a", "name": "Changed", "draft": True},
               {"id": "b", "name": "New", "draft": True}, {"id": "c", "name": "Existing", "draft": True}, {}]
    candidates = review_import(yaml.safe_dump(records), "yaml", repository)
    assert [c.status for c in candidates] == ["identical", "duplicate_in_import", "new", "potential_duplicate", "invalid"]
    assert commit_import(candidates, [2], repository)[0].status == "added"
    assert len(repository.list()) == 2


def test_stale_review_cannot_overwrite(repository):
    candidates = review_import("- id: a\n  name: First\n  draft: true\n", "yaml", repository)
    repository.add({"id": "a", "name": "Second", "draft": True})
    assert commit_import(candidates, [0], repository)[0].status == "rejected"
    assert repository.get("a")["name"] == "Second"


def test_csv_candidate_import(repository):
    candidates = review_import("Name;Address;Website;Opening hours;Notes\nCafé;Bern;;Mon-Fri 9-18;Check hours\n", "csv", repository)
    candidate = candidates[0]
    assert candidate.status == "new"
    assert candidate.record["name"] == "Café"
    assert candidate.record["location"] == "Bern"
    assert "opening_hours" not in candidate.record
    assert candidate.record["provenance"]["candidate"]["opening hours"] == "Mon-Fri 9-18"
    assert commit_import(candidates, [0], repository)[0].status == "added"
    assert review_import("Name,Address\nCafé,Bern\n", "csv", repository)[0].status == "potential_duplicate"


def test_csv_large_field(repository):
    notes = "x" * 140000
    candidates = review_import("Name,Notes\nMuseum," + notes + "\n", "csv", repository)
    assert candidates[0].record["provenance"]["candidate"]["notes"] == notes


def test_csv_incomplete_and_invalid_candidates(repository):
    candidates = review_import("Name,Website,Notes\n,https://example.org,Check\n,,Only notes\n", "csv", repository)
    assert candidates[0].status == "new"
    assert candidates[1].status == "invalid"


def test_csv_overview(repository):
    repository.add({"id": "a", "name": "=Example", "draft": True, "opening_hours": [
        {"days": ["Mon"], "times": ["09:00-12:00"]}]})
    output = export_destinations(repository, "csv")
    assert "name,address,website,opening hours,notes" in output
    assert "'=Example" in output
    assert "Mon: 09:00-12:00" in output
    assert "provider_ids" not in output


def test_csv_malformed_document(repository):
    with pytest.raises(ValueError, match="Invalid CSV"):
        review_import('Name,Notes\nMuseum,"unfinished', "csv", repository)


@pytest.mark.parametrize("metadata", [
    {"provider_ids": {"example": 123}},
    {"tags": "tag"},
    {"provenance": {"candidate": None}},
    {"provenance": {"candidate": {"notes": 123}}},
])
def test_invalid_metadata_rejected(repository, metadata):
    with pytest.raises(ValueError):
        repository.add({"id": "a", "name": "Example", "draft": True, **metadata})


def test_resolve_uses_one_snapshot(repository, monkeypatch):
    repository.add({"id": "a", "name": "Example", "location": "Address", "opening_hours": [{"days": ["Mon"], "times": ["00:00-24:00"]}]})
    from unittest.mock import Mock
    original = repository.list
    snapshot = Mock(wraps=original)
    monkeypatch.setattr(repository, "list", snapshot)
    resolved = resolve_plan({"stops": [{"destination_id": "a", "service_minutes": 10},
                                       {"destination_id": "a", "service_minutes": 20}]}, repository)
    assert [stop["service_minutes"] for stop in resolved["stops"]] == [10, 20]
    snapshot.assert_called_once_with()


def test_csv_formula_with_leading_spaces(repository):
    repository.add({"id": "a", "name": "  =Example", "draft": True})
    assert "'  =Example" in export_destinations(repository, "csv")


def test_malformed_yaml_import(repository):
    with pytest.raises(ValueError, match="Invalid YAML"):
        review_import("- [", "yaml", repository)


def test_selected_export_preserves_order(repository):
    repository.add({"id": "a", "name": "First", "draft": True})
    repository.add({"id": "b", "name": "Second", "draft": True})
    assert [record["id"] for record in yaml.safe_load(
        export_destinations(repository, "yaml", ["b", "a"]))] == ["b", "a"]
    with pytest.raises(ValueError, match="Unknown destination"):
        export_destinations(repository, "yaml", ["missing"])


def test_draft_activation_is_atomic(repository):
    draft = {"id": "a", "name": "Example", "draft": True, "notes": "Verify hours"}
    repository.add(draft)
    with pytest.raises(ValueError, match="location"):
        repository.replace("a", {**draft, "draft": False})
    with pytest.raises(ValueError, match="opening interval"):
        repository.replace("a", {**draft, "draft": False, "location": "Bern"})
    assert repository.get("a") == draft
    active = {**draft, "draft": False, "location": "Bern",
              "opening_hours": [{"days": ["Mon"], "times": ["00:00-24:00"]}]}
    repository.replace("a", active)
    assert resolve_plan({"stops": [{"destination_id": "a"}]}, repository)["stops"][0] == active


def test_draft_requires_valid_structure(repository):
    with pytest.raises(ValueError):
        repository.add({"id": "a", "name": "Example", "draft": True,
                        "opening_hours": [{"days": ["Mon"], "times": ["12:00-08:00"]}]})


def test_csv_import_is_draft_with_notes(repository):
    candidate = review_import("Name,Notes\nMuseum,Verify hours\n", "csv", repository)[0]
    assert candidate.record["draft"] is True
    assert candidate.record["notes"] == "Verify hours"
    assert commit_import([candidate], [0], repository)[0].status == "added"
    assert "Verify hours" in export_destinations(repository, "csv")


def test_cleared_notes_do_not_restore_imported_notes(repository):
    candidate = review_import("Name,Notes\nMuseum,Original notes\n", "csv", repository)[0]
    assert commit_import([candidate], [0], repository)[0].status == "added"
    record = repository.get(candidate.record["id"])
    record["notes"] = ""
    repository.replace(record["id"], record)
    assert repository.get(record["id"])["notes"] == ""
    assert "Original notes" not in export_destinations(repository, "csv")
