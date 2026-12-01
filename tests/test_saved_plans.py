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
