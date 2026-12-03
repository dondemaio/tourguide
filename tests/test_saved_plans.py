import pytest
import yaml
from saved_plans import migrate_legacy_plan
from application import Application


def test_saved_plan_migration(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("{}")
    legacy = tmp_path / "destinations.yaml"
    legacy.write_text("- {id: a, name: Museum, draft: true}")
    path = tmp_path / "waypoints.yaml"
    endpoint = {"location": "Example", "time_window": ["2026-12-01T08:00", "2026-12-01T18:00"]}
    plan = {"timezone": "Europe/Zurich", "start": endpoint, "end": endpoint,
            "stops": [{"destination_id": "a", "service_minutes": 15}]}
    path.write_text(yaml.safe_dump(plan))
    plan = migrate_legacy_plan(plan)
    app = Application.from_files(config, legacy, path)
    assert app.default_plan() == plan
    path.unlink()
    app = Application.from_files(config, legacy, path)
    assert app.default_plan() == plan
    with pytest.raises(ValueError, match="referenced"):
        app.delete_destination("a")
    key = app.plans.save("Second", plan)
    assert len(app.plans.list()) == 2
    app.plans.save("Renamed", plan, key)
    assert app.plans.list()[1]["name"] == "Renamed"
    with pytest.raises(ValueError):
        app.plans.save(" renamed ", plan)
    app.plans.delete(key)
    app.plans.delete("default")
    app.delete_destination("a")
    assert Application.from_files(config, legacy, path).plans.list() == []


def test_upgrade_v1_and_api(tmp_path):
    import sqlite3
    from fastapi.testclient import TestClient
    from api import create_app
    from sqlite_destinations import SqliteDestinationRepository
    config = tmp_path / "config.yaml"
    config.write_text("{}")
    legacy = tmp_path / "destinations.yaml"
    path = tmp_path / "waypoints.yaml"
    database = tmp_path / "tourguide.db"
    repo = SqliteDestinationRepository(database)
    repo.add({"id": "a", "name": "Museum", "draft": True})
    with sqlite3.connect(database) as db:
        db.execute("DROP TABLE route_visits")
        db.execute("DROP TABLE route_plans")
        db.execute("PRAGMA user_version=1")
    endpoint = {"location": "Example", "time_window": ["2026-12-01T08:00", "2026-12-01T18:00"]}
    plan = {"timezone": "Europe/Zurich", "start": endpoint, "end": endpoint,
            "stops": [{"destination_id": "a"}]}
    path.write_text(yaml.safe_dump(plan))
    plan = migrate_legacy_plan(plan)
    app = Application.from_files(config, legacy, path)
    with TestClient(create_app(app)) as client:
        assert client.get("/api/plans/default").json() == plan
        assert client.get("/api/plans").json()[0]["plan"] == plan
        response = client.post("/api/plans", json={"name": "Copy", "plan": plan})
        assert response.status_code == 201
        key = response.json()["id"]
        assert client.put("/api/plans/" + key, json={"name": "Updated", "plan": plan}).status_code == 200
        assert client.delete("/api/destinations/a").status_code == 422
        assert client.delete("/api/plans/" + key).status_code == 204
        assert client.delete("/api/plans/default").status_code == 204
        assert client.delete("/api/destinations/a").status_code == 204


def test_validation_without_providers(tmp_path):
    from fastapi.testclient import TestClient
    from api import create_app
    from sqlite_destinations import SqliteDestinationRepository
    from destinations import resolve_plan
    repo = SqliteDestinationRepository(tmp_path / "catalog.db")
    repo.add({"id": "a", "name": "Museum", "location": "Example",
              "opening_hours": [{"days": ["Mon"], "times": ["09:00-10:00"]}],
              "default_service_minutes": 30})
    app = Application(repo, {}, tmp_path / "unused.yaml")
    plan = {"timezone": "Europe/Zurich", "same_start_location": True,
            "start": {"location": "Start", "time_window": ["2026-12-01T08:00"] * 2},
            "end": {"location": "Independent", "time_window": ["2026-12-01T18:00"] * 2},
            "stops": [{"destination_id": "a", "service_minutes": 30}]}
    plan = migrate_legacy_plan(plan)
    assert resolve_plan(plan, repo)["end"]["location"] == "Start"
    with TestClient(create_app(app)) as client:
        result = client.post("/api/plans/validate", json=plan).json()
        assert not result["feasible"]
        assert result["issues"][0]["code"] == "CLOSED"
        assert client.post("/api/plans", json={"name": "Infeasible", "plan": plan}).status_code == 201
        assert app.plans.list()[0]["plan"] == plan
        plan["stops"][0]["required"] = False
        result = client.post("/api/plans/validate", json=plan).json()
        assert result["feasible"]
        assert result["issues"][0]["severity"] == "warning"
        assert "Europe/Zurich" in client.get("/api/timezones").json()
    assert repo.get("a")["default_service_minutes"] == 30


def test_failed_legacy_plan_migration_rolls_back(tmp_path):
    import sqlite3
    from sqlite_destinations import SqliteDestinationRepository
    database = tmp_path / "catalog.db"
    SqliteDestinationRepository(database)
    with sqlite3.connect(database) as db:
        db.execute("DROP TABLE route_visits")
        db.execute("DROP TABLE route_plans")
        db.execute("PRAGMA user_version=1")
    endpoint = {"location": "Example", "time_window": ["2026-12-01T08:00", "2026-12-01T18:00"]}
    plan = {"timezone": "Europe/Zurich", "start": endpoint, "end": endpoint,
            "stops": [{"destination_id": "missing"}]}
    path = tmp_path / "waypoints.yaml"
    path.write_text(yaml.safe_dump(plan))
    with pytest.raises(ValueError, match="Unknown destination"):
        SqliteDestinationRepository(database, legacy_plan=path)
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert not db.execute("SELECT name FROM sqlite_master WHERE name IN ('route_plans','route_visits')").fetchall()
    plan["stops"] = []
    path.write_text(yaml.safe_dump(plan))
    repo = SqliteDestinationRepository(database, legacy_plan=path)
    from saved_plans import SavedPlans
    assert SavedPlans(repo).list()[0]["plan"] == migrate_legacy_plan(plan)


def test_upgrade_v2_preserves_plan_identity(tmp_path):
    import json
    import sqlite3
    from sqlite_destinations import SqliteDestinationRepository
    from saved_plans import SavedPlans
    database = tmp_path / "catalog.db"
    SqliteDestinationRepository(database)
    old = {"timezone": "Europe/Zurich", "start": {"location": "A", "time_window": ["2026-12-01T08:00", "2026-12-01T09:00"]},
           "end": {"location": "B", "time_window": ["2026-12-01T16:00", "2026-12-01T18:00"]}, "stops": []}
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO route_plans VALUES (?, ?, ?, ?)", ("existing", "Trip", "trip", json.dumps(old)))
        db.execute("PRAGMA user_version=2")
    repo = SqliteDestinationRepository(database)
    assert SavedPlans(repo).list() == [{"id": "existing", "name": "Trip", "plan": migrate_legacy_plan(old)}]
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
