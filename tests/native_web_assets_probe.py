"""Integration smoke test: real Uvicorn, locally provisioned assets, no Docker."""
import base64
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import requests


ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "leaflet/leaflet.js", "leaflet/leaflet.css",
    "markercluster/leaflet.markercluster.js", "markercluster/MarkerCluster.css",
    "markercluster/MarkerCluster.Default.css", "swagger/swagger-ui-bundle.js",
    "swagger/swagger-ui.css", "redoc/redoc.standalone.js",
}
VENDOR = "/static/vendor/"


class AssetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and "src" in attributes:
            url = attributes["src"]
        elif tag == "link" and attributes.get("rel") == "stylesheet":
            url = attributes["href"]
        else:
            return
        assert url.startswith("/"), f"Unexpected external script or stylesheet: {url}"
        if url.startswith(VENDOR):
            self.assets.append((url, attributes.get("integrity")))


def get(base, path):
    response = requests.get(base + path, timeout=10)
    response.raise_for_status()
    assert response.content, path
    return response


def probe(base):
    seen = set()
    for page in ("/", "/destinations", "/docs", "/redoc"):
        links = AssetLinks()
        links.feed(get(base, page).text)
        assert links.assets, page
        for url, integrity in links.assets:
            asset = get(base, url)
            seen.add(url.removeprefix(VENDOR))
            if integrity:
                algorithm, expected = integrity.split("-", 1)
                digest = hashlib.new(algorithm, asset.content).digest()
                assert base64.b64encode(digest).decode("ascii") == expected, url
    assert EXPECTED <= seen, EXPECTED - seen
    for name in ("marker-icon.png", "marker-icon-2x.png", "marker-shadow.png", "layers.png", "layers-2x.png"):
        assert get(base, VENDOR + "leaflet/images/" + name).content.startswith(b"\x89PNG\r\n\x1a\n")
    assert get(base, "/openapi.json").json()["info"]["title"] == "Tourguide"
    print("Native Uvicorn Web UI, vendor assets, Leaflet integrity and API documentation verified")


def main():
    with tempfile.TemporaryDirectory(prefix="tourguide-native-") as temporary:
        tmp = Path(temporary)
        config = tmp / "config.yaml"
        config.write_text("{}\n")
        env = {**os.environ,
               "TOURGUIDE_CONFIG": str(config),
               "TOURGUIDE_DESTINATIONS": str(tmp / "destinations.yaml"),
               "TOURGUIDE_PLAN": str(tmp / "waypoints.yaml"),
               "TOURGUIDE_DATABASE": str(tmp / "tourguide.db")}
        # Exercise the native default, not Docker's or a developer's override.
        env.pop("TOURGUIDE_VENDOR_DIR", None)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        with (tmp / "uvicorn.log").open("w+") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "api:app", "--app-dir", str(ROOT / "src"),
                 "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    assert process.poll() is None, "Native Uvicorn exited during startup"
                    try:
                        if get(base, "/api/health").json() == {"status": "ok"}:
                            break
                    except requests.RequestException:
                        time.sleep(0.25)
                else:
                    raise AssertionError("Native Uvicorn did not become ready")
                probe(base)
            except BaseException:
                log.seek(0)
                print(log.read(), file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    main()
