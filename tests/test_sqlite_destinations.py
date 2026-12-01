import pytest

from destinations import YamlDestinationRepository
from sqlite_destinations import SqliteDestinationRepository


def test_round_trip(tmp_path):
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path)
    record = {"id": "a", "name": "Museum", "draft": True, "notes": "",
              "opening_hours": [], "tags": [], "provenance": {"candidate": {"notes": "old"}}}
    repo.add(record)
    assert SqliteDestinationRepository(path).list() == [record]
    repo.add({"id": "b", "name": "Other", "draft": True})
    with pytest.raises(ValueError):
        repo.replace("a", {**record, "name": " OTHER "})
    assert repo.get("a") == record
    repo.replace("a", {**record, "name": "Updated"})
    assert repo.list()[0]["name"] == "Updated"
    repo.delete("a")
    assert len(repo.list()) == 1


def test_migration_once(tmp_path):
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    record = {"id": "a", "name": "Museum", "draft": True}
    legacy.add(record)
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path, legacy)
    assert repo.list() == [record]
    repo.delete("a")
    assert SqliteDestinationRepository(path, legacy).list() == []


def test_failed_migration_rolls_back(tmp_path):
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    legacy.path.write_text("- {id: a, name: Museum}\n- {id: b, name: museum}\n")
    path = tmp_path / "catalog.db"
    with pytest.raises(ValueError):
        SqliteDestinationRepository(path, legacy)
    legacy.path.write_text("- {id: a, name: Museum}\n")
    assert SqliteDestinationRepository(path, legacy).list() == [{"id": "a", "name": "Museum"}]


def test_unquoted_date_migration_and_import(tmp_path):
    from destination_exchange import review_import, commit_import
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    content = """- id: a
  name: Museum
  draft: true
  opening_hours:
    - date: 2026-12-01
      times: ["09:00-18:00"]
"""
    legacy.path.write_text(content)
    repo = SqliteDestinationRepository(tmp_path / "catalog.db", legacy)
    assert repo.get("a")["opening_hours"][0]["date"] == "2026-12-01"
    candidates = review_import(content.replace("id: a", "id: b").replace("Museum", "Gallery"), "yaml", repo)
    assert commit_import(candidates, [0], repo)[0].status == "added"
    assert repo.get("b")["opening_hours"][0]["date"] == "2026-12-01"
