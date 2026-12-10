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
    assert repo.list() == []
    repo.add(record)
    repo.delete("a")
    assert SqliteDestinationRepository(path, legacy).list() == []


def test_failed_migration_rolls_back(tmp_path):
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    legacy.path.write_text("- {id: a, name: Museum}\n- {id: b, name: museum}\n")
    path = tmp_path / "catalog.db"
    assert SqliteDestinationRepository(path, legacy).list() == []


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
    repo.add(legacy.get("a"))
    assert repo.get("a")["opening_hours"][0]["date"] == "2026-12-01"
    candidates = review_import(content.replace("- id: a\n  name:", "- name:").replace("Museum", "Gallery"), "yaml", repo)
    assert commit_import(candidates, [0], repo)[0].status == "added"
    assert repo.get(candidates[0].record["id"])["opening_hours"][0]["date"] == "2026-12-01"


def test_concurrent_unique_names(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    path = tmp_path / "catalog.db"
    SqliteDestinationRepository(path)

    def add(i):
        try:
            SqliteDestinationRepository(path).add({"id": str(i), "name": "Same", "draft": True})
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(add, range(8))) == 1
    assert len(SqliteDestinationRepository(path).list()) == 1


def test_application_restart(tmp_path):
    from application import Application
    config = tmp_path / "config.yaml"
    config.write_text("{}")
    legacy = tmp_path / "destinations.yaml"
    plan = tmp_path / "plan.yaml"
    app = Application.from_files(config, legacy, plan)
    app.add_destination({"id": "a", "name": "Museum", "draft": True})
    assert Application.from_files(config, legacy, plan).get_destination("a")["name"] == "Museum"


def test_yaml_provenance_dates(tmp_path):
    from destination_exchange import review_import, commit_import
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    content = """- id: a
  name: Museum
  draft: true
  provenance:
    imported_at: 2026-12-01
    nested:
      - timestamp: 2026-12-01T12:30:00Z
"""
    legacy.path.write_text(content)
    repo = SqliteDestinationRepository(tmp_path / "catalog.db", legacy)
    expected = {"imported_at": "2026-12-01",
                "nested": [{"timestamp": "2026-12-01T12:30:00+00:00"}]}
    repo.add(legacy.get("a"))
    assert repo.get("a")["provenance"] == expected
    candidates = review_import(content.replace("- id: a\n  name:", "- name:").replace("Museum", "Gallery"), "yaml", repo)
    assert commit_import(candidates, [0], repo)[0].status == "added"
    assert repo.get(candidates[0].record["id"])["provenance"] == expected


@pytest.mark.parametrize("value", [float("nan"), {1: "value"}, {"a", "b"}, b"bytes"])
def test_unsupported_provenance_rejected(tmp_path, value):
    repo = SqliteDestinationRepository(tmp_path / "catalog.db")
    with pytest.raises(ValueError, match="JSON-compatible"):
        repo.add({"id": "a", "name": "Museum", "draft": True,
                  "provenance": {"value": value}})
    assert repo.list() == []


@pytest.mark.parametrize("end_date", ["2027-01-03", "'2027-01-03'"])
def test_date_range_migration_and_import(tmp_path, end_date):
    from destination_exchange import review_import, commit_import
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    content = f"""- id: a
  name: Museum
  draft: true
  opening_hours:
    - date: 2026-12-24
      end_date: {end_date}
      times: []
"""
    legacy.path.write_text(content)
    expected = [{"date": "2026-12-24", "end_date": "2027-01-03", "times": []}]
    assert legacy.get("a")["opening_hours"] == expected
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path, legacy)
    repo.add(legacy.get("a"))
    assert repo.get("a")["opening_hours"] == expected
    candidates = review_import(content.replace("- id: a\n  name:", "- name:").replace("Museum", "Gallery"), "yaml", repo)
    assert commit_import(candidates, [0], repo)[0].status == "added"
    assert SqliteDestinationRepository(path).get(candidates[0].record["id"])["opening_hours"] == expected


def test_deleted_database_is_not_recreated(tmp_path):
    import sqlite3
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path)
    path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        repo.list()
    assert not path.exists()
    assert SqliteDestinationRepository(path).list() == []
