from unittest.mock import Mock

import pytest

from fastapi.testclient import TestClient

from api import create_app


def test_destination_management_page():
    with TestClient(create_app(Mock())) as client:
        page = client.get("/destinations")
        assert page.status_code == 200
        assert "Destination catalog" in page.text
        assert 'id="catalog-view"' in page.text
        assert 'id="editor-view" class="panel" hidden' in page.text
        assert 'id="drawer"' not in page.text
        assert "Review import" in page.text
        assert 'id="exchange-view" class="panel" hidden' in page.text
        assert 'id="record-id"' not in page.text
        assert 'id="name-matches"' in page.text
        assert 'id="name-error"' in page.text
        for field in ("draft", "notes", "hours", "recurring", "dates", "status-filter"):
            assert f'id="{field}"' in page.text
        assert client.get("/static/destinations.js").status_code == 200
        assert client.get("/static/destinations.css").status_code == 200
        assert 'href="/destinations"' in client.get("/").text


def test_catalog_returns_existing_destinations(tmp_path):
    from application import Application
    from destinations import YamlDestinationRepository

    repository = YamlDestinationRepository(tmp_path / "destinations.yaml")
    record = {"id": "museum", "name": "Museum", "location": "Example address", "draft": True}
    repository.add(record)
    with TestClient(create_app(Application(repository, {}, tmp_path / "plan.yaml"))) as client:
        assert client.get("/api/destinations").json() == [record]


def test_destination_name_uniqueness(tmp_path):
    from destinations import YamlDestinationRepository

    repository = YamlDestinationRepository(tmp_path / "destinations.yaml")
    first = {"id": "first", "name": "Museum", "draft": True}
    second = {"id": "second", "name": "Gallery", "draft": True}
    repository.add(first)
    repository.add(second)
    with pytest.raises(ValueError, match="name already exists"):
        repository.add({"id": "third", "name": " museum ", "draft": True})
    with pytest.raises(ValueError, match="name already exists"):
        repository.replace("second", {"id": "second", "name": "MUSEUM", "draft": True})
    repository.replace("first", {"id": "first", "name": "MUSEUM", "draft": True})
    assert repository.get("first")["name"] == "MUSEUM"
    assert repository.get("second") == second


def test_api_rejects_incomplete_activation(tmp_path):
    from application import Application
    from destinations import YamlDestinationRepository

    repository = YamlDestinationRepository(tmp_path / "destinations.yaml")
    draft = {"id": "a", "name": "Museum", "draft": True, "notes": "Check hours"}
    with TestClient(create_app(Application(repository, {}, tmp_path / "plan.yaml"))) as client:
        assert client.post("/api/destinations", json=draft).status_code == 201
        assert client.put("/api/destinations/a", json={**draft, "draft": False}).status_code == 422
        assert client.get("/api/destinations/a").json() == draft
