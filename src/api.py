import logging
import sqlite3
import base64
import hashlib
import hmac
import json
import secrets
import os
from zoneinfo import available_timezones
from pathlib import Path
from requests import get as http_get
from dataclasses import asdict
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.docs import get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html, get_redoc_html
from pydantic import BaseModel, ConfigDict, Field
from requests.exceptions import RequestException

from application import Application
from destination_exchange import ImportCandidate, review_records
from discovery import ENDPOINT, MAX_RESULTS, discover
from solver import NoRouteFoundError
from website_enrichment import review_website
from website_fetch import WebsiteUnavailable


logger = logging.getLogger(__name__)


from saved_plans import StrictModel, Plan, validate_plan
from planning import PlanValidationError, prepare_plan
from destinations import resolve_plan, duplicate_matches, validate_destination, validate_completeness, replacement_record


class SavedPlanRequest(StrictModel):
    name: str
    plan: Plan


class CoordinatePreviewRequest(StrictModel):
    location: str = Field(min_length=1, max_length=4096)


class EnrichmentWeeklyHours(StrictModel):
    days: list[Annotated[str, Field(max_length=16)]] = Field(min_length=1, max_length=7)
    times: list[Annotated[str, Field(max_length=16)]] = Field(max_length=100)


class EnrichmentRequest(StrictModel):
    name: str = Field(min_length=1, max_length=512)
    website: str = Field(min_length=1, max_length=2048)
    location: str = Field(default="", max_length=4096)
    opening_hours: list[EnrichmentWeeklyHours] = Field(default_factory=list, max_length=14)


class CoordinateMaintenanceRequest(StrictModel):
    mode: Literal['missing', 'refresh', 'all'] = 'missing'


class ImportRequest(StrictModel):
    content: str = Field(max_length=2_000_000)
    format: Literal["yaml"]


class Candidate(StrictModel):
    index: int
    status: str
    record: dict | None
    message: str = ""
    review_signature: str = ""


class CommitRequest(StrictModel):
    candidates: list[Candidate]
    selected_indices: list[int]


class DiscoveryRequest(StrictModel):
    query: str = Field(min_length=1, max_length=120)
    bounds: list[float] = Field(min_length=4, max_length=4)
    polygon: list[list[float]] | None = Field(default=None, min_length=3, max_length=1000)


class DiscoveryImportRequest(StrictModel):
    candidates: list[Candidate] = Field(min_length=1, max_length=MAX_RESULTS)
    use_opening_hours: bool = False


class ExportRequest(StrictModel):
    format: Literal["yaml"]
    ids: list[str] | None = None


def create_app(application=None):
    web = Path(__file__).parent / "web"
    vendor = Path(os.getenv("TOURGUIDE_VENDOR_DIR", str(web / "vendor")))

    @asynccontextmanager
    async def lifespan(app):
        if application is None and not vendor.is_dir():
            logger.warning("Local web assets not found at %s. Run npm run provision-assets "
                           "before using the web UI or API documentation.", vendor)
        app.state.application = application or Application.from_files(
            os.getenv("TOURGUIDE_CONFIG", "config.yaml"),
            os.getenv("TOURGUIDE_DESTINATIONS", "data/destinations.yaml"),
            os.getenv("TOURGUIDE_PLAN", "data/waypoints.yaml"),
            os.getenv("TOURGUIDE_DATABASE"))
        yield

    app = FastAPI(title="Tourguide", lifespan=lifespan, docs_url=None, redoc_url=None)
    review_secret = secrets.token_bytes(32)

    def sign_candidate(candidate, purpose="file"):
        payload = json.dumps(candidate, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
        signature = hmac.new(review_secret, (purpose + ":" + encoded).encode("ascii"), hashlib.sha256).hexdigest()
        return encoded + "." + signature

    def browser_value(value):
        # JavaScript represents JSON numbers as IEEE-754 doubles.
        if type(value) is int and abs(value) > 2**53:
            try:
                return int(float(value))
            except OverflowError:
                return None
        if isinstance(value, dict):
            return {key: browser_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [browser_value(item) for item in value]
        return value

    def verified_candidate(token, purpose="file"):
        try:
            encoded, signature = token.split(".", 1)
            expected = hmac.new(review_secret, (purpose + ":" + encoded).encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError("Invalid signature")
            return json.loads(base64.urlsafe_b64decode(encoded))
        except (ValueError, UnicodeError, TypeError) as exc:
            raise ValueError("Invalid or expired review; repeat the search or file review") from exc
    app.mount("/static/vendor", StaticFiles(directory=vendor, check_dir=False), name="vendor")
    app.mount("/static", StaticFiles(directory=web), name="static")

    @app.get("/docs", include_in_schema=False)
    def swagger_docs(request: Request):
        root = request.scope.get("root_path", "").rstrip("/")
        return get_swagger_ui_html(
            openapi_url=root + app.openapi_url, title="Tourguide - Swagger UI",
            swagger_js_url=root + "/static/vendor/swagger/swagger-ui-bundle.js",
            swagger_css_url=root + "/static/vendor/swagger/swagger-ui.css",
            swagger_favicon_url=root + "/static/favicon.svg",
            oauth2_redirect_url=root + "/docs/oauth2-redirect",
            swagger_ui_parameters={"validatorUrl": None})

    @app.get("/docs/oauth2-redirect", include_in_schema=False)
    def swagger_redirect():
        return get_swagger_ui_oauth2_redirect_html()

    @app.get("/redoc", include_in_schema=False)
    def redoc_docs(request: Request):
        root = request.scope.get("root_path", "").rstrip("/")
        return get_redoc_html(
            openapi_url=root + app.openapi_url, title="Tourguide - ReDoc",
            redoc_js_url=root + "/static/vendor/redoc/redoc.standalone.js",
            redoc_favicon_url=root + "/static/favicon.svg", with_google_fonts=False)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(web / "index.html")

    @app.get("/destinations", include_in_schema=False)
    def destination_page():
        return FileResponse(web / "destinations.html")

    def service(request: Request):
        return request.app.state.application

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request, exc):
        logger.error("Catalog database operation failed: %s", exc)
        return JSONResponse(status_code=503, content={"detail": "Catalog database unavailable; check the database and restart Tourguide"})

    @app.exception_handler(PlanValidationError)
    async def invalid_plan(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc), "issues": exc.issues})

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(NoRouteFoundError)
    async def no_route(request, exc):
        return JSONResponse(status_code=409, content={
            "detail": str(exc), "solver_status": exc.status})

    @app.exception_handler(RequestException)
    @app.exception_handler(RuntimeError)
    async def provider_error(request, exc):
        # Provider exceptions can contain credentials or private addresses.
        logger.warning("Route provider or application operation failed: %s", type(exc).__name__)
        return JSONResponse(status_code=502, content={"detail": "Route provider or application operation failed"})

    @app.get("/tiles/{z}/{x}/{y}.png")
    def map_tile(request: Request, z: int, x: int, y: int):
        if not 0 <= z <= 22 or not 0 <= x < 2**z or not 0 <= y < 2**z:
            raise HTTPException(status_code=404, detail="Invalid tile coordinates")
        settings = service(request).config.get("map", {})
        upstream = settings.get("tile_upstream", "http://tiles:80/tile/{z}/{x}/{y}.png")
        try:
            with http_get(upstream.format(z=z, x=x, y=y), timeout=(3, 15),
                          allow_redirects=False, stream=True) as result:
                if result.status_code == 404:
                    raise HTTPException(status_code=404, detail="Tile unavailable")
                if result.status_code != 200 or result.headers.get("Content-Type", "").split(";")[0] != "image/png":
                    raise HTTPException(status_code=502, detail="Invalid tile provider response")
                data = bytearray()
                for chunk in result.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > 2_000_000:
                        raise HTTPException(status_code=502, detail="Tile response too large")
                return Response(content=bytes(data), media_type="image/png",
                                headers={"Cache-Control": "public, max-age=86400"})
        except RequestException as exc:
            raise HTTPException(status_code=502, detail="Local tile service unavailable") from exc

    @app.get("/api/map-config")
    def map_config(request: Request):
        settings = service(request).config.get("map", {})
        return {"tile_url": settings.get("tile_url", "/tiles/{z}/{x}/{y}.png"),
                "max_zoom": settings.get("max_zoom", 19)}

    @app.get("/api/timezones")
    def timezones():
        return sorted(available_timezones())

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/plans/default")
    def default_plan(request: Request):
        return service(request).default_plan()

    @app.get("/api/plans")
    def plans(request: Request):
        return service(request).plans.list()

    @app.post("/api/plans", status_code=201)
    def add_plan(body: SavedPlanRequest, request: Request):
        return {"id": service(request).plans.save(body.name, body.plan.model_dump(exclude_none=True, exclude_unset=True))}

    @app.put("/api/plans/{key}")
    def replace_plan(key: str, body: SavedPlanRequest, request: Request):
        return {"id": service(request).plans.save(body.name, body.plan.model_dump(exclude_none=True, exclude_unset=True), key)}

    @app.delete("/api/plans/{key}", status_code=204)
    def delete_plan(key: str, request: Request):
        service(request).plans.delete(key)
        return Response(status_code=204)

    @app.post("/api/plans/validate")
    def validate_route(plan: Plan, request: Request):
        definition = validate_plan(plan.model_dump(exclude_none=True, exclude_unset=True))
        issues = []
        prepare_plan(resolve_plan(definition, service(request).repository), issues)
        return {"issues": issues, "feasible": not any(i["severity"] == "error" for i in issues)}

    @app.post("/api/routes")
    def route(plan: Plan, request: Request):
        return service(request).calculate(validate_plan(plan.model_dump(exclude_none=True, exclude_unset=True)))

    @app.get("/api/destinations")
    def destinations(request: Request):
        return service(request).list_destinations()

    @app.get("/api/destinations/{key}")
    def destination(key: str, request: Request):
        try:
            return service(request).get_destination(key)
        except ValueError as exc:
            raise HTTPException(404, "Destination not found") from exc

    @app.post("/api/destinations/duplicate-check")
    def check_duplicates(record: dict, request: Request):
        records = service(request).list_destinations()
        previous = next((item for item in records if item["id"] == record.get("id")), None)
        normalized = replacement_record(previous, record) if previous is not None else validate_destination(record)
        validate_completeness(normalized)
        return duplicate_matches(normalized, records)

    @app.post("/api/destinations/preview-enrichment")
    def preview_enrichment(body: EnrichmentRequest):
        """Retrieve review-only suggestions; no catalog read or write is needed."""
        try:
            return review_website(body.name, body.website, body.location,
                                  [rule.model_dump() for rule in body.opening_hours])
        except WebsiteUnavailable as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/destinations/preview-coordinates")
    def preview_coordinates(body: CoordinatePreviewRequest, request: Request):
        return service(request).preview_coordinates(body.location)

    @app.post("/api/destinations/resolve-coordinates")
    def resolve_catalog_coordinates(request: Request, body: CoordinateMaintenanceRequest = CoordinateMaintenanceRequest()):
        report = service(request).resolve_catalog_coordinates(body.mode)
        if report is None:
            raise HTTPException(409, "Coordinate maintenance already running")
        return report

    @app.post("/api/destinations/{key}/resolve-coordinates")
    def resolve_coordinates(key: str, request: Request):
        return service(request).resolve_destination_coordinates(key)

    @app.post("/api/destinations", status_code=201)
    def add(record: dict, request: Request):
        return service(request).add_destination(record)

    @app.put("/api/destinations/{key}")
    def replace(key: str, record: dict, request: Request):
        return service(request).replace_destination(key, record)

    @app.delete("/api/destinations/{key}", status_code=204)
    def delete(key: str, request: Request):
        service(request).delete_destination(key)
        return Response(status_code=204)

    @app.get("/api/import/resources/{resource}")
    def import_resource(resource: str):
        resources = Path(__file__).resolve().parent / "resources" / "exchange" / "destinations"
        files = {"format": "format.md", "schema": "schema.json", "example": "example.yaml"}
        if resource == "instructions":
            content = (resources / "ai_instructions.md").read_text(encoding="utf-8") + "\n\n"
            content += "\n\n".join((resources / path).read_text(encoding="utf-8") for path in files.values())
            return PlainTextResponse(content)
        if resource not in files:
            raise HTTPException(404, "Unknown format resource")
        return PlainTextResponse((resources / files[resource]).read_text(encoding="utf-8"))

    @app.post("/api/discovery/search")
    def discovery_search(body: DiscoveryRequest, request: Request, response: Response):
        try:
            endpoint = service(request).config.get("discovery", {}).get("endpoint", ENDPOINT)
            records, truncated = discover(body.query, body.bounds, body.polygon, endpoint=endpoint)
        except RequestException as exc:
            upstream_response = exc.response
            code = upstream_response.status_code if upstream_response is not None else None
            logger.warning("Discovery provider request failed: %s", exc)
            detail = f"Overpass returned HTTP {code}" if code is not None else f"Overpass request failed ({type(exc).__name__})"
            raise HTTPException(status_code=502, detail=detail + "; try again later") from exc
        except RuntimeError as exc:
            logger.warning("Discovery provider response failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        # Keep the existing candidate-array response contract while explicitly
        # reporting that the provider returned more than the bounded result set.
        response.headers["X-Tourguide-Discovery-Truncated"] = str(truncated).lower()
        results = review_records(records, service(request).repository)
        payloads = [asdict(candidate) for candidate in results]
        return [{**payload, "review_signature": sign_candidate(payload, "discovery")} for payload in payloads]

    @app.post("/api/discovery/import")
    def discovery_import(body: DiscoveryImportRequest, request: Request):
        # Search indices are scoped to individual responses. Verify the original
        # signatures before assigning fresh indices to a cross-search batch.
        candidates = []
        seen = set()
        for index, candidate in enumerate(body.candidates):
            original = verified_candidate(candidate.review_signature, "discovery")
            payload = candidate.model_dump(exclude={"review_signature"})
            if payload != original and payload != browser_value(original):
                raise ValueError("Invalid or expired discovery review; repeat the search")
            record = original["record"]
            key = (record or {}).get("provider_ids", {}).get("osm")
            if not key or key in seen:
                raise ValueError("Invalid or duplicate discovery candidate")
            seen.add(key)
            if body.use_opening_hours and record.get("opening_hours"):
                record = {**record, "draft": False,
                          "provenance": {**record["provenance"], "opening_hours_accepted": True},
                          "notes": "OSM opening hours (accepted for planning): " + record["provenance"]["osm_tags"]["opening_hours"]}
            candidates.append(ImportCandidate(index, original["status"], record, original["message"]))
        return service(request).commit(candidates, list(range(len(candidates))))

    @app.post("/api/import/review")
    def review(body: ImportRequest, request: Request):
        results = service(request).review(body.content, body.format)
        payloads = [asdict(candidate) for candidate in results]
        return [{**payload, "review_signature": sign_candidate(payload)} for payload in payloads]

    @app.post("/api/import/commit")
    def commit(body: CommitRequest, request: Request):
        candidates = []
        seen = set()
        for candidate in body.candidates:
            payload = candidate.model_dump(exclude={"review_signature"})
            original = verified_candidate(candidate.review_signature)
            if candidate.index in seen or (payload != original and payload != browser_value(original)):
                raise ValueError("Invalid or expired import review; review the file again")
            seen.add(candidate.index)
            candidates.append(ImportCandidate(**original))
        if len(set(body.selected_indices)) != len(body.selected_indices):
            raise ValueError("Duplicate selected import index")
        if not set(body.selected_indices) <= seen:
            raise ValueError("Unknown import candidate index")
        return service(request).commit(candidates, body.selected_indices)

    @app.post("/api/export")
    def export(body: ExportRequest, request: Request):
        content = service(request).export(body.format, body.ids)
        return PlainTextResponse(content, media_type="application/yaml")

    return app


app = create_app()
