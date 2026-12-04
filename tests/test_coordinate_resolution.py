from unittest.mock import Mock

import pytest

from coordinate_resolution import resolve_locations
from destinations import YamlDestinationRepository
from sqlite_destinations import SqliteDestinationRepository


@pytest.fixture(params=[YamlDestinationRepository, SqliteDestinationRepository])
def repo(request, tmp_path):
    return request.param(tmp_path / "catalog")


def test_resolution_and_address_change(repo):
    record = {"id": "a", "name": "Museum", "location": "Address", "draft": True}
    repo.add(record)
    geocoder = Mock()
    geocoder.geocode.return_value = ["8.5,47.3"]
    config = {"geocoder": {"backend": "nominatim"}}
    nodes = [{**repo.get("a"), "visit_index": 0}]
    assert resolve_locations(nodes, repo, geocoder, config, None) == ["8.5,47.3"]
    stored = repo.get("a")["coordinates"]
    assert stored == {"longitude": 8.5, "latitude": 47.3, "location": "Address", "source": "nominatim"}
    assert resolve_locations([{**repo.get("a"), "visit_index": 0}], repo, geocoder, config, None) == ["8.5,47.3"]
    geocoder.geocode.assert_called_once_with(["Address"])
    repo.replace("a", {**record, "name": "Gallery"})
    assert repo.get("a")["coordinates"] == stored
    repo.replace("a", {**repo.get("a"), "location": "New address"})
    assert "coordinates" not in repo.get("a")
    repo.store_coordinates("a", stored)
    assert "coordinates" not in repo.get("a")


def test_manual_coordinates_and_clear(repo):
    record = {"id": "a", "name": "Museum", "location": "Address", "draft": True,
              "coordinates": {"longitude": 8, "latitude": 47, "location": "Address", "source": "manual"}}
    repo.add(record)
    repo.store_coordinates("a", {**record["coordinates"], "longitude": 9})
    assert repo.get("a") == record
    repo.replace("a", {**record, "coordinates": None})
    assert "coordinates" not in repo.get("a")


@pytest.mark.parametrize("latitude", [91, float("nan"), True, "47"])
def test_invalid_coordinates(repo, latitude):
    with pytest.raises(ValueError):
        repo.add({"id": "a", "name": "Museum", "location": "Address", "draft": True,
                  "coordinates": {"longitude": 8, "latitude": latitude, "location": "Address", "source": "manual"}})
