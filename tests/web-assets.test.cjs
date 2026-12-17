const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { copyAssets } = require("../scripts/provision-web-assets.cjs");

function fixture(t) {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "tourguide-vendor-test-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const modules = path.join(root, "node_modules");
    const destination = path.join(root, "vendor");
    const files = {
        "leaflet/dist/leaflet.js": "leaflet",
        "leaflet/dist/leaflet.css": "leaflet css",
        "leaflet/dist/images/marker-icon.png": "marker",
        "leaflet/LICENSE": "leaflet license",
        "leaflet.markercluster/dist/leaflet.markercluster.js": "cluster",
        "leaflet.markercluster/dist/MarkerCluster.css": "cluster css",
        "leaflet.markercluster/dist/MarkerCluster.Default.css": "cluster default css",
        "leaflet.markercluster/MIT-LICENCE.txt": "cluster license",
        "swagger-ui-dist/swagger-ui-bundle.js": "swagger",
        "swagger-ui-dist/swagger-ui.css": "swagger css",
        "swagger-ui-dist/LICENSE": "swagger license",
        "redoc/bundles/redoc.standalone.js": "redoc",
        "redoc/LICENSE": "redoc license"
    };
    for (const [name, contents] of Object.entries(files)) {
        const target = path.join(modules, name);
        fs.mkdirSync(path.dirname(target), { recursive: true });
        fs.writeFileSync(target, contents);
    }
    return { root, modules, destination };
}

test("asset provisioning creates the native and Docker directory layout including images and licenses", t => {
    const { modules, destination } = fixture(t);
    copyAssets(modules, destination);
    const expected = {
        "leaflet/leaflet.js": "leaflet",
        "leaflet/leaflet.css": "leaflet css",
        "leaflet/images/marker-icon.png": "marker",
        "leaflet/LICENSE": "leaflet license",
        "markercluster/leaflet.markercluster.js": "cluster",
        "markercluster/MarkerCluster.css": "cluster css",
        "markercluster/MarkerCluster.Default.css": "cluster default css",
        "markercluster/MIT-LICENCE.txt": "cluster license",
        "swagger/swagger-ui-bundle.js": "swagger",
        "swagger/swagger-ui.css": "swagger css",
        "swagger/LICENSE": "swagger license",
        "redoc/redoc.standalone.js": "redoc",
        "redoc/LICENSE": "redoc license"
    };
    for (const [name, contents] of Object.entries(expected)) {
        assert.equal(fs.readFileSync(path.join(destination, name), "utf8"), contents);
    }
});

test("re-provisioning replaces only managed assets and leaves unrelated files alone", t => {
    const { modules, destination } = fixture(t);
    copyAssets(modules, destination);
    fs.writeFileSync(path.join(destination, "leaflet", "obsolete.js"), "old");
    fs.writeFileSync(path.join(destination, "custom.txt"), "keep");
    fs.writeFileSync(path.join(modules, "leaflet", "dist", "leaflet.js"), "updated");
    copyAssets(modules, destination);
    assert.equal(fs.readFileSync(path.join(destination, "leaflet", "leaflet.js"), "utf8"), "updated");
    assert.equal(fs.existsSync(path.join(destination, "leaflet", "obsolete.js")), false);
    assert.equal(fs.readFileSync(path.join(destination, "custom.txt"), "utf8"), "keep");
});

test("failed staging preserves the previous complete copy and removes temporary staging", t => {
    const { root, modules, destination } = fixture(t);
    copyAssets(modules, destination);
    fs.writeFileSync(path.join(modules, "leaflet", "dist", "leaflet.js"), "updated");
    fs.unlinkSync(path.join(modules, "redoc", "bundles", "redoc.standalone.js"));
    assert.throws(() => copyAssets(modules, destination));
    assert.equal(fs.readFileSync(path.join(destination, "leaflet", "leaflet.js"), "utf8"), "leaflet");
    assert.equal(fs.readFileSync(path.join(destination, "redoc", "redoc.standalone.js"), "utf8"), "redoc");
    assert.deepEqual(fs.readdirSync(root).sort(), ["node_modules", "vendor"]);
});
