from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api import create_app
from application import Application
from destinations import YamlDestinationRepository
from sqlite_destinations import SqliteDestinationRepository


@pytest.fixture(params=[YamlDestinationRepository, SqliteDestinationRepository])
def editor(tmp_path, monkeypatch, request):
    repo = request.param(tmp_path / "catalog")
    geocoder = Mock()
    geocoder.resolve.return_value = ("8,47", "Matched address")
    monkeypatch.setattr("application.create_geocoder", lambda config: geocoder)
    app = Application(repo, {"geocoder": {"backend": "nominatim"}}, tmp_path / "plan")
    with TestClient(create_app(app)) as client:
        yield client, repo, geocoder


def test_preview_and_save_without_duplicate_lookup(editor):
    client, repo, geocoder = editor
    preview = client.post("/api/destinations/preview-coordinates", json={"location": "Address"})
    assert preview.status_code == 200
    coordinates = preview.json()
    assert coordinates["matched_address"] == "Matched address"
    assert repo.list() == []
    record = {"id": "a", "name": "A", "draft": True, "location": "Address", "coordinates": coordinates}
    assert client.post("/api/destinations", json=record).json() == record
    geocoder.resolve.assert_called_once_with("Address")
    assert repo.get("a") == record


def test_save_and_change_address(editor):
    client, repo, geocoder = editor
    record = {"id": "a", "name": "A", "draft": True, "location": "Address"}
    saved = client.post("/api/destinations", json=record).json()
    assert saved["coordinates"]["matched_address"] == "Matched address"
    assert client.put("/api/destinations/a", json={**record, "name": "B"}).json()["coordinates"] == saved["coordinates"]
    geocoder.resolve.assert_called_once_with("Address")
    geocoder.resolve.return_value = ("9,48", "New match")
    saved = client.put("/api/destinations/a", json={**record, "location": "New"}).json()
    assert saved["coordinates"]["location"] == "New"
    assert saved["coordinates"]["longitude"] == 9
    assert geocoder.resolve.call_count == 2
    geocoder.resolve.side_effect = RuntimeError("Private provider error")
    failed = client.put("/api/destinations/a", json={**record, "location": "Bad"})
    assert failed.status_code == 200
    assert "coordinates" not in failed.json()
    assert repo.get("a")["location"] == "Bad"
    assert client.post("/api/destinations/preview-coordinates", json={"location": "Bad"}).status_code == 422


def test_literal_coordinates(editor):
    client, repo, geocoder = editor
    response = client.post("/api/destinations/preview-coordinates", json={"location": "8,47"})
    assert response.json() == {"longitude": 8, "latitude": 47, "location": "8,47", "source": "location"}
    geocoder.resolve.assert_not_called()
