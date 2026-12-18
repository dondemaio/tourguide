/* Builds the same local browser assets for Docker and native development. */
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const PACKAGES = [
    "leaflet@1.9.4",
    "leaflet.markercluster@1.5.3",
    "swagger-ui-dist@5.31.2",
    "redoc@2.5.4"
];
const DIRECTORIES = ["leaflet", "markercluster", "swagger", "redoc"];

function copyLicenses(source, target) {
    const licenses = fs.readdirSync(source).filter(name => name.startsWith("LICENSE"));
    if (!licenses.length) throw new Error("Missing license in " + source);
    for (const name of licenses) {
        fs.copyFileSync(path.join(source, name), path.join(target, name));
    }
}

function copyAssets(modules, destination) {
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    const stage = fs.mkdtempSync(path.join(path.dirname(destination), ".tourguide-vendor-"));
    try {
        const leaflet = path.join(modules, "leaflet");
        const markercluster = path.join(modules, "leaflet.markercluster");
        const swagger = path.join(modules, "swagger-ui-dist");
        const redoc = path.join(modules, "redoc");

        fs.cpSync(path.join(leaflet, "dist"), path.join(stage, "leaflet"), { recursive: true });
        copyLicenses(leaflet, path.join(stage, "leaflet"));
        fs.cpSync(path.join(markercluster, "dist"), path.join(stage, "markercluster"), { recursive: true });
        fs.copyFileSync(path.join(markercluster, "MIT-LICENCE.txt"), path.join(stage, "markercluster", "MIT-LICENCE.txt"));

        fs.mkdirSync(path.join(stage, "swagger"));
        for (const name of ["swagger-ui-bundle.js", "swagger-ui.css"]) {
            fs.copyFileSync(path.join(swagger, name), path.join(stage, "swagger", name));
        }
        copyLicenses(swagger, path.join(stage, "swagger"));

        fs.mkdirSync(path.join(stage, "redoc"));
        fs.copyFileSync(path.join(redoc, "bundles", "redoc.standalone.js"), path.join(stage, "redoc", "redoc.standalone.js"));
        copyLicenses(redoc, path.join(stage, "redoc"));

        // Keep the previous assets if installation or staging fails. Replace
        // only the four managed directories, not other user-supplied files.
        fs.mkdirSync(destination, { recursive: true });
        for (const name of DIRECTORIES) {
            const target = path.join(destination, name);
            fs.rmSync(target, { recursive: true, force: true });
            fs.renameSync(path.join(stage, name), target);
        }
    } finally {
        fs.rmSync(stage, { recursive: true, force: true });
    }
}

function provision(destination) {
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), "tourguide-web-assets-"));
    try {
        // These dependencies supply standalone browser distributions. Install
        // them in isolation so neither the frontend test dependencies nor the
        // project's lockfile/node_modules are modified.
        const args = ["install", "--prefix", temp, "--no-save", "--no-package-lock",
            "--ignore-scripts", "--no-audit", "--no-fund", ...PACKAGES];
        // npm run sets npm_execpath; execute its CLI through Node, also on Windows.
        const npm = process.env.npm_execpath;
        const result = spawnSync(npm ? process.execPath : "npm",
            npm ? [npm, ...args] : args, { cwd: temp, stdio: "inherit" });
        if (result.error) throw result.error;
        if (result.status !== 0) throw new Error("npm asset installation failed");
        copyAssets(path.join(temp, "node_modules"), destination);
        console.log("Local web assets provisioned at " + destination);
    } finally {
        fs.rmSync(temp, { recursive: true, force: true });
    }
}

if (require.main === module) {
    try {
        provision(path.resolve(process.argv[2] || path.join(ROOT, "src", "web", "vendor")));
    } catch (error) {
        console.error("Web asset provisioning failed: " + error.message);
        process.exitCode = 1;
    }
}

module.exports = { copyAssets };
