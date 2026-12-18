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


def _discovery_search(client, monkeypatch, id=1, hours="24/7"):
    from discovery import normalize_element, ENDPOINT
    record = normalize_element({"type":"node", "id":id, "lat":47.42, "lon":8.62+id/1000,
                                "tags":{"name":f"Bakery {id}", "shop":"bakery", "opening_hours":hours}})
    mocked = Mock(return_value=([record], False))
    monkeypatch.setattr("api.discover", mocked)
    response = client.post("/api/discovery/search", json={"query":"bakery","bounds":[47.4,8.6,47.5,8.7]})
    assert response.status_code == 200, response.text
    assert response.headers["X-Tourguide-Discovery-Truncated"] == "false"
    mocked.assert_called_once_with("bakery", [47.4,8.6,47.5,8.7], None,
                                   endpoint=client.app.state.application.config.get("discovery", {}).get("endpoint", ENDPOINT))
    return response.json()[0]


def test_discovery_batch_import_across_searches(client, monkeypatch):
    first = _discovery_search(client, monkeypatch)
    second = _discovery_search(client, monkeypatch, 2, "PH off")
    assert first["index"] == second["index"] == 0
    assert first["record"]["draft"] is True
    assert client.get("/api/destinations").json() == []
    response = client.post("/api/discovery/import", json={"candidates":[first, second], "use_opening_hours":True})
    assert response.status_code == 200, response.text
    assert [item["status"] for item in response.json()] == ["added","added"]
    assert [item["index"] for item in response.json()] == [0,1]
    records = {item["provider_ids"]["osm"]:item for item in client.get("/api/destinations").json()}
    assert records["node/1"]["draft"] is False
    assert records["node/1"]["provenance"]["opening_hours_accepted"] is True
    assert records["node/2"]["draft"] is True
    assert _discovery_search(client, monkeypatch)["status"] == "conflict"
    # Replaying the original signed candidates may not overwrite anything.
    response = client.post("/api/discovery/import", json={"candidates":[first,second]})
    assert [item["status"] for item in response.json()] == ["rejected","rejected"]
    assert len(client.get("/api/destinations").json()) == 2


def test_discovery_import_defaults_to_draft(client, monkeypatch):
    client.app.state.application.config["discovery"] = {"endpoint":"http://custom-overpass/api/interpreter"}
    candidate = _discovery_search(client, monkeypatch)
    response = client.post("/api/discovery/import", json={"candidates":[candidate]})
    assert response.json()[0]["status"] == "added"
    assert client.get("/api/destinations").json()[0]["draft"] is True


def test_discovery_import_rejects_tampering_and_wrong_review_type(client, monkeypatch):
    candidate = _discovery_search(client, monkeypatch)
    assert client.post("/api/discovery/import", json={"candidates":[candidate,candidate]}).status_code == 422
    assert client.post("/api/import/commit", json={"candidates":[candidate],"selected_indices":[0]}).status_code == 422
    candidate["record"]["draft"] = False
    assert client.post("/api/discovery/import", json={"candidates":[candidate]}).status_code == 422
    file_candidate = client.post("/api/import/review", json={"format":"yaml","content":"- {name: Bakery, draft: true}"}).json()[0]
    assert client.post("/api/discovery/import", json={"candidates":[file_candidate]}).status_code == 422
    assert client.get("/api/destinations").json() == []


def test_discovery_invalid_area_and_provider_failure(client, monkeypatch):
    from requests.exceptions import Timeout
    from discovery import discover
    monkeypatch.setattr("api.discover", discover)
    response = client.post("/api/discovery/search", json={"query":"bakery","bounds":[20,0,0,20]})
    assert response.status_code == 422
    monkeypatch.setattr("discovery.requests.post", Mock(side_effect=Timeout("private upstream information")))
    response = client.post("/api/discovery/search", json={"query":"bakery","bounds":[47.4,8.6,47.5,8.7]})
    assert response.status_code == 502
    assert "private upstream information" not in response.text


def test_discovery_country_scale_partial_results_are_reviewable(client, monkeypatch):
    from discovery import MAX_RESULTS
    elements = [{"type":"node","id":key,"lat":47.42,"lon":8.62+key/10000,
                 "tags":{"name":f"Bakery {key}","shop":"bakery"}}
                for key in range(1, MAX_RESULTS + 2)]
    provider = Mock()
    provider.return_value.json.return_value = {"elements":elements}
    monkeypatch.setattr("discovery.requests.post", provider)
    response = client.post("/api/discovery/search", json={"query":"bakery","bounds":[45.5,5.5,48.2,11.0]})
    assert response.status_code == 200, response.text
    assert response.headers["X-Tourguide-Discovery-Truncated"] == "true"
    candidates = response.json()
    assert len(candidates) == MAX_RESULTS
    first = candidates[0]
    assert first["review_signature"] and first["status"] == "new"
    assert client.post("/api/discovery/import", json={"candidates":[first]}).json()[0]["status"] == "added"


def test_website_enrichment_preview_is_read_only(client, monkeypatch):
    import json
    record={"id":"bakery","name":"Example Bakery","website":"https://shop.example/","draft":True,
            "location":"Old address","opening_hours":[{"days":["Mon"],"times":["09:00-18:00"]}]}
    client.app.state.application.repository.add(record)
    metadata={"@type":"Bakery","name":"Example Bakery","address":{"streetAddress":"Main 12","addressLocality":"Winterthur"},
              "openingHours":"Mo 08:00-18:00"}
    fetch=Mock(return_value=("https://shop.example/contact",'<script type="application/ld+json">'+json.dumps(metadata)+'</script>'))
    monkeypatch.setattr("website_enrichment.fetch_html",fetch)
    payload={key:record[key] for key in ("name","website","location","opening_hours")}
    response=client.post("/api/destinations/preview-enrichment",json=payload)
    assert response.status_code==200,response.text
    result=response.json()
    assert result["source_url"]=="https://shop.example/contact"
    assert [p["field"] for p in result["proposals"]]==["location","opening_hours"]
    assert result["proposals"][0]["proposed"]=="Main 12, Winterthur"
    assert result["proposals"][1]["day"]=="mon"
    assert client.get("/api/destinations").json()==[record]
    fetch.assert_called_once_with(record["website"])


def test_website_enrichment_rejects_invalid_input_before_network(client, monkeypatch):
    fetch=Mock()
    monkeypatch.setattr("website_enrichment.fetch_html",fetch)
    base={"name":"Example Bakery","website":"https://shop.example/"}
    for changes in ({"name":" "},{"opening_hours":[{"days":["Mon"],"times":["18:00-08:00"]}]},
                    {"opening_hours":[{"date":"2026-12-25","times":[]}]},{"unexpected":"field"}):
        response=client.post("/api/destinations/preview-enrichment",json={**base,**changes})
        assert response.status_code==422,response.text
    fetch.assert_not_called()
    assert client.get("/api/destinations").json()==[]


def test_website_enrichment_failures_are_explicit_and_do_not_mutate(client, monkeypatch):
    from website_fetch import UnsafeWebsiteURL, WebsiteUnavailable
    for exception, status in ((UnsafeWebsiteURL("Private network target"),422),
                              (WebsiteUnavailable("Website returned HTTP 404; business status is unknown"),502)):
        fetch=Mock(side_effect=exception)
        monkeypatch.setattr("website_enrichment.fetch_html",fetch)
        response=client.post("/api/destinations/preview-enrichment",json={"name":"Example Bakery","website":"https://shop.example/"})
        assert response.status_code==status,response.text
        assert response.json()["detail"]==str(exception)
    assert client.get("/api/destinations").json()==[]
