from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api import create_app
from application import Application
from destinations import YamlDestinationRepository
from sqlite_destinations import SqliteDestinationRepository


@pytest.fixture(params=[YamlDestinationRepository, SqliteDestinationRepository])
def client(tmp_path, request):
    plan = tmp_path / "plan.yaml"
    plan.write_text("stops: []\n", encoding="utf-8")
    application = Application(request.param(tmp_path / "catalog"), {}, plan)
    with TestClient(create_app(application)) as client:
        yield client


def test_health_and_default_plan(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    response = client.get("/api/plans/default")
    if client.app.state.application.plans is None:
        assert response.json() == {"stops": []}
    else:
        assert response.status_code == 422


def test_destination_crud(client):
    record = {"id": "a", "name": "Museum", "location": "Example address", "opening_hours": [{"days": ["Mon"], "times": ["09:00-18:00"]}]}
    assert client.post("/api/destinations", json=record).status_code == 201
    assert client.get("/api/destinations/a").json() == record
    record["name"] = "Updated"
    assert client.put("/api/destinations/a", json=record).status_code == 200
    assert client.get("/api/destinations").json() == [record]
    assert client.delete("/api/destinations/a").status_code == 204
    assert client.get("/api/destinations/a").status_code == 404


def test_invalid_destination(client):
    assert client.post("/api/destinations", json={"name": "Missing ID"}).status_code == 422


def test_import_and_export(client):
    response = client.post("/api/import/review", json={
        "format": "yaml", "content": "- name: Museum\n  location: Example\n  draft: true\n"})
    assert response.status_code == 200
    candidates = response.json()
    assert candidates[0]["status"] == "new"
    response = client.post("/api/import/commit", json={
        "candidates": candidates, "selected_indices": [0]})
    assert response.json()[0]["status"] == "added"
    assert "Museum" in client.post("/api/export", json={"format": "yaml"}).text


def test_route_contract(client, monkeypatch):
    calculate = Mock(return_value={"route": {}, "rendering": {}})
    monkeypatch.setattr(client.app.state.application, "calculate", calculate)
    endpoint = {"location": "Example", "time_window": ["2026-11-23T09:00", "2026-11-23T10:00"]}
    plan = {"timezone": "Europe/Zurich", "start": endpoint, "end": endpoint,
            "stops": [{"destination_id": "a"}]}
    from saved_plans import migrate_legacy_plan
    plan = migrate_legacy_plan(plan)
    assert client.post("/api/routes", json=plan).status_code == 200
    calculate.assert_called_once_with(plan)
    plan["stops"][0]["required"] = "false"
    assert client.post("/api/routes", json=plan).status_code == 422


@pytest.mark.parametrize("key", ["museum/123", ".", "..", "a b", "a?b", "a#b", "a%2Fb"])
def test_unsupported_destination_ids_rejected(client, key):
    record = {"id": key, "name": "Museum", "location": "Example address", "opening_hours": [{"days": ["Mon"], "times": ["09:00-18:00"]}]}
    assert client.post("/api/destinations", json=record).status_code == 422
    response = client.post("/api/import/review", json={
        "format": "yaml", "content": f"- id: '{key}'\n  name: Museum\n  draft: true\n"})
    assert response.json()[0]["status"] == "invalid"
    assert client.get("/api/destinations").json() == []


def test_url_safe_destination_id(client):
    record = {"id": "museum-123_a.v2", "name": "Museum", "location": "Example address", "opening_hours": [{"days": ["Mon"], "times": ["09:00-18:00"]}]}
    assert client.post("/api/destinations", json=record).status_code == 201
    assert client.get("/api/destinations/museum-123_a.v2").json() == record
    assert client.put("/api/destinations/museum-123_a.v2", json=record).status_code == 200
    assert client.delete("/api/destinations/museum-123_a.v2").status_code == 204


def test_import_review_tampering_rejected(client):
    candidates = client.post("/api/import/review", json={"format": "yaml", "content": "- name: Museum\n  location: Example\n  draft: true\n"}).json()
    candidates[0]["record"]["name"] = "Changed"
    response = client.post("/api/import/commit", json={"candidates": candidates, "selected_indices": [0]})
    assert response.status_code == 422
    assert client.get("/api/destinations").json() == []


@pytest.mark.parametrize("change", ["status", "index", "signature", "duplicate", "unknown", "duplicate_selection"])
def test_invalid_import_commit_contract(client, change):
    candidates = client.post("/api/import/review", json={"format": "yaml", "content": "- name: Museum\n  location: Example\n  draft: true\n"}).json()
    selected = [0]
    if change == "status":
        candidates[0]["status"] = "identical"
    elif change == "index":
        candidates[0]["index"] = 1
    elif change == "signature":
        candidates[0].pop("review_signature")
    elif change == "duplicate":
        candidates.append(candidates[0].copy())
    elif change == "unknown":
        selected = [1]
    else:
        selected = [0, 0]
    assert client.post("/api/import/commit", json={"candidates": candidates, "selected_indices": selected}).status_code == 422
    assert client.get("/api/destinations").json() == []


def test_blocked_candidate_does_not_block_unrelated_candidate(client):
    assert client.post("/api/destinations", json={"id": "existing", "name": "Museum", "location": "A", "draft": True}).status_code == 201
    response = client.post("/api/import/review", json={"format": "yaml", "content": "- {name: Museum, location: B, draft: true}\n- {name: Gallery, location: B, draft: true}\n"})
    assert [row["status"] for row in response.json()] == ["potential_duplicate", "new"]


def test_duplicate_check_accepts_coordinate_removal(client):
    record = {"id": "a", "name": "Museum", "location": "A", "draft": True, "coordinates": {"latitude": 1, "longitude": 2, "location": "A", "source": "manual"}}
    assert client.post("/api/destinations", json=record).status_code == 201
    record["coordinates"] = None
    assert client.post("/api/destinations/duplicate-check", json=record).json() == []
    assert client.put("/api/destinations/a", json=record).status_code == 200


def test_import_numeric_roundtrip(client):
    content = "- {name: Museum, location: A, draft: true, coordinates: {latitude: 1.0, longitude: 2.0, location: A, source: manual}}"
    candidates = client.post("/api/import/review", json={"format": "yaml", "content": content}).json()
    candidates[0]["record"]["coordinates"]["latitude"] = 1
    candidates[0]["record"]["coordinates"]["longitude"] = 2
    response = client.post("/api/import/commit", json={"candidates": candidates, "selected_indices": [0]})
    assert response.status_code == 200
    assert response.json()[0]["status"] == "added"


def test_exchange_resources(client):
    import yaml
    for resource in ("format", "schema", "example", "instructions"):
        response = client.get("/api/import/resources/" + resource)
        assert response.status_code == 200
        assert response.text.strip()
    example = client.get("/api/import/resources/example").text
    assert all("id" not in row for row in yaml.safe_load(example))
    candidates = client.post("/api/import/review", json={"format": "yaml", "content": example}).json()
    assert all(row["status"] == "new" for row in candidates)
    assert client.get("/api/import/resources/unknown").status_code == 404


def test_import_large_integer_roundtrip(client):
    content = "- {name: Museum, draft: true, provenance: {number: 9007199254740993}}"
    candidates = client.post("/api/import/review", json={"format": "yaml", "content": content}).json()
    candidates[0]["record"]["provenance"]["number"] = 9007199254740992
    response = client.post("/api/import/commit", json={"candidates": candidates, "selected_indices": [0]})
    assert response.status_code == 200
    assert response.json()[0]["status"] == "added"
    assert client.get("/api/destinations").json()[0]["provenance"]["number"] == 9007199254740993


def test_exchange_schema(client):
    import yaml
    from jsonschema import Draft202012Validator, FormatChecker
    schema = client.get("/api/import/resources/schema").json()
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    example = yaml.safe_load(client.get("/api/import/resources/example").text)
    validator.validate(example)
    assert not validator.is_valid([{"id": "a", "name": "Museum", "draft": True}])
    assert not validator.is_valid([{"name": "Museum"}])
    assert not validator.is_valid([{"name": "Museum", "draft": True, "provenance": {"candidate": {"notes": 1}}}])
    assert validator.is_valid([{"name": "Museum", "location": "A", "opening_hours": [{"days": ["Mon", "Tuesday"], "times": ["09:00-18:00"]}]}])


def test_local_map_defaults(client):
    assert client.get("/api/map-config").json() == {
        "tile_url": "/tiles/{z}/{x}/{y}.png", "max_zoom": 19}
    assert client.get("/tiles/2/4/0.png").status_code == 404


def test_local_tile_proxy(client, monkeypatch):
    upstream = Mock()
    upstream.__enter__ = Mock(return_value=upstream)
    upstream.__exit__ = Mock(return_value=False)
    upstream.status_code = 200
    upstream.headers = {"Content-Type": "image/png"}
    upstream.iter_content.return_value = [b"png"]
    get = Mock(return_value=upstream)
    monkeypatch.setattr("api.http_get", get)
    response = client.get("/tiles/2/1/0.png")
    assert response.status_code == 200
    assert response.content == b"png"
    assert get.call_args.args[0] == "http://tiles:80/tile/2/1/0.png"
    assert get.call_args.kwargs["allow_redirects"] is False


def test_api_documentation_uses_local_assets(client):
    swagger = client.get("/docs")
    assert swagger.status_code == 200
    assert "/static/vendor/swagger/swagger-ui-bundle.js" in swagger.text
    assert "/static/vendor/swagger/swagger-ui.css" in swagger.text
    assert '"validatorUrl": null' in swagger.text
    redoc = client.get("/redoc")
    assert redoc.status_code == 200
    assert "/static/vendor/redoc/redoc.standalone.js" in redoc.text
    for document in (swagger, redoc):
        assert "https://cdn" not in document.text
        assert "https://fonts.googleapis.com" not in document.text
        assert "/static/favicon.svg" in document.text
    assert client.get("/openapi.json").status_code == 200
