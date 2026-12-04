from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from api import create_app
from application import Application
from sqlite_destinations import SqliteDestinationRepository


@pytest.fixture
def application(tmp_path, monkeypatch):
    repo = SqliteDestinationRepository(tmp_path / "catalog.db")
    for key in ("missing", "automatic", "manual", "bad", "empty"):
        record = {"id": key, "name": key, "draft": True}
        if key != "empty":
            record["location"] = key
        if key in ("automatic", "manual"):
            record["coordinates"] = {"latitude": 47, "longitude": 8, "location": key,
                                     "source": "manual" if key == "manual" else "nominatim"}
        repo.add(record)
    geocoder = Mock()
    def geocode(locations):
        if locations == ["bad"]:
            raise RuntimeError("Private provider details")
        return ["9,48"]
    geocoder.geocode.side_effect = geocode
    monkeypatch.setattr("application.create_geocoder", lambda config: geocoder)
    return Application(repo, {"geocoder": {"backend": "nominatim"}}, tmp_path / "plan.yaml")


@pytest.mark.parametrize("mode,count", [("missing", 1), ("refresh", 2), ("all", 3)])
def test_maintenance(application, mode, count):
    with TestClient(create_app(application)) as client:
        response = client.post("/api/destinations/resolve-coordinates", json={"mode": mode})
        assert response.status_code == 200
        report = response.json()
        assert report["resolved"] == count
        assert report["failed"] == 1
        assert report["skipped"] == 4 - count
        assert report["failures"][0]["destination_id"] == "bad"
        assert report["failures"][0]["name"] == "bad"
        assert report["failures"][0]["location"] == "bad"
        assert "Private" not in str(report)
        assert application.repository.get("missing")["coordinates"]["longitude"] == 9
        assert application.repository.get("manual")["coordinates"]["longitude"] == (9 if mode == "all" else 8)
        assert application.repository.get("automatic")["coordinates"]["longitude"] == (8 if mode == "missing" else 9)
        assert client.post("/api/destinations/resolve-coordinates", json={"mode": "missing"}).json()["resolved"] == 0


def test_concurrent_and_invalid_request(application):
    with TestClient(create_app(application)) as client:
        assert client.post("/api/destinations/resolve-coordinates", json={"mode": "invalid"}).status_code == 422
        with application.coordinate_maintenance_lock:
            assert client.post("/api/destinations/resolve-coordinates").status_code == 409
        assert client.post("/api/destinations/resolve-coordinates").json()["mode"] == "missing"


def test_compare_and_store(application):
    repo = application.repository
    old = repo.get("manual")["coordinates"]
    corrected = {**old, "longitude": 10}
    repo.replace("manual", {**repo.get("manual"), "coordinates": corrected})
    assert not repo.store_coordinates("manual", {**old, "longitude": 9}, expected=old)
    assert repo.get("manual")["coordinates"] == corrected
