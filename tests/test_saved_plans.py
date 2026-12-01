import pytest
import yaml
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
