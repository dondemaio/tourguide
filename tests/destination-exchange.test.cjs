const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {JSDOM} = require("jsdom");

const html = readFileSync("src/web/destinations.html", "utf8");
const script = readFileSync("src/web/destinations.js", "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));
const response = (data, status = 200) => ({
    ok: status < 400, status,
    headers: {get: () => typeof data === "string" ? "text/plain" : "application/json"},
    json: async () => data, text: async () => data
});
const candidate = (index, status) => ({index, status, record: {name: "Candidate " + index}, review_signature: "token" + index});

async function setup(t) {
    const dom = new JSDOM(html, {runScripts: "outside-only", url: "https://tourguide.test/destinations"});
    t.after(() => dom.window.close());
    const w = dom.window;
    const $ = id => w.document.getElementById(id);
    const calls = [], downloads = [];
    const handlers = new Map();
    handlers.set("/api/map-config", () => response({tile_url:"/tiles/{z}/{x}/{y}.png",max_zoom:19}));
    handlers.set("/api/destinations", () => response([{id:"a", name:"Alpha", draft:true}, {id:"b", name:"Beta", draft:true}]));
    w.fetch = async (path, options = {}) => {
        const body = options.body ? JSON.parse(options.body) : undefined;
        calls.push({path, body});
        assert.ok(handlers.has(path), "Unexpected request: " + path);
        return handlers.get(path)(body);
    };
    w.scrollTo = () => {};
    w.URL.createObjectURL = () => "blob:test";
    w.URL.revokeObjectURL = () => {};
    w.HTMLAnchorElement.prototype.click = function () { downloads.push(this.download); };
    w.eval(script);
    await tick();
    $("exchange-open").click();
    assert.equal($("exchange-view").hidden, false);
    const file = (content = "- name: Test") => {
        Object.defineProperty($("import-file"), "files", {configurable:true, value:[{size:content.length,text:async()=>content}]});
        $("import-file").dispatchEvent(new w.Event("change"));
    };
    const click = async id => { $(id).click(); await tick(); };
    const checks = () => [...$("import-results").querySelectorAll("input[type=checkbox]")];
    return {w,$,calls,downloads,handlers,file,click,checks};
}

test("review, select only new, clear, and commit selected candidates", async t => {
    const { $, handlers, file, click, checks, calls } = await setup(t);
    for (const id of ["import-select","import-clear","import-commit"]) assert.equal($(id).disabled,true);
    handlers.set("/api/import/review", () => response([candidate(0,"new"),candidate(1,"conflict"),candidate(2,"new")]));
    file(); await click("import-review");
    assert.deepEqual(checks().map(c=>c.disabled),[false,true,false]);
    await click("import-select");
    assert.deepEqual(checks().map(c=>c.checked),[true,false,true]);
    await click("import-clear");
    assert.equal($("import-commit").disabled,true);
    checks()[2].click();
    handlers.set("/api/import/commit", () => response([candidate(2,"added")]));
    await click("import-commit");
    assert.deepEqual(calls.find(c=>c.path==="/api/import/commit").body,{candidates:[candidate(2,"new")],selected_indices:[2]});
    assert.match($("exchange-status").textContent,/1 imported; 0 rejected/);
    assert.equal($("import-commit").disabled,true);
});

test("busy review disables actions and failed re-review clears old selection", async t => {
    const {$,handlers,file,click,checks} = await setup(t);
    handlers.set("/api/import/review",()=>response([candidate(0,"new")]));
    file(); await click("import-review"); await click("import-select");
    let finish;
    handlers.set("/api/import/review",()=>new Promise(resolve=>{finish=resolve;}));
    $("import-review").click(); await tick();
    for(const id of ["import-review","import-commit","export-download","exchange-close"]) assert.equal($(id).disabled,true);
    assert.equal(checks().length,0);
    finish(response({detail:"Review failed"},422)); await tick();
    assert.match($("exchange-status").textContent,/Review failed/);
    assert.equal($("import-review").disabled,false);
    assert.equal($("import-commit").disabled,true);
    assert.equal(checks().length,0);
});

test("partial import result survives catalog refresh failure", async t => {
    const {$,handlers,file,click} = await setup(t);
    handlers.set("/api/import/review",()=>response([candidate(0,"new"),candidate(1,"new")]));
    file(); await click("import-review"); await click("import-select");
    handlers.set("/api/import/commit",()=>response([candidate(0,"added"),candidate(1,"rejected")]));
    handlers.set("/api/destinations",()=>response({detail:"Unavailable"},503));
    await click("import-commit");
    assert.match($("exchange-status").textContent,/1 imported; 1 rejected.*Catalog refresh failed: Unavailable/);
    assert.equal($("import-commit").disabled,true);
});

test("export all and filtered destinations", async t => {
    const {$,handlers,click,calls,downloads} = await setup(t);
    handlers.set("/api/export",()=>response("[]"));
    await click("export-download");
    $("search").value="Alpha"; $("export-scope").value="filtered";
    await click("export-download");
    assert.deepEqual(calls.filter(c=>c.path==="/api/export").map(c=>c.body),[{format:"yaml",ids:null},{format:"yaml",ids:["a"]}]);
    assert.deepEqual(downloads,["tourguide-destinations.yaml","tourguide-destinations.yaml"]);
});

test("collapsed AI resource copy, fallback and error feedback", async t => {
    const {w,$,handlers} = await setup(t);
    const details=w.document.querySelector(".format-resources details");
    const button=w.document.querySelector('[data-copy-resource="instructions"]');
    const copied=[];
    Object.defineProperty(w,"isSecureContext",{value:true});
    Object.defineProperty(w.navigator,"clipboard",{value:{writeText:async text=>{copied.push(text);}}});
    handlers.set("/api/import/resources/instructions",()=>response("AI instructions"));
    assert.equal(details.open,false);
    button.click(); await tick();
    assert.deepEqual(copied,["AI instructions"]);
    assert.equal(button.title,"Copied!");
    assert.equal(details.open,false);
    w.navigator.clipboard.writeText=async()=>{throw Error("Denied");};
    w.document.execCommand=command=>{assert.equal(command,"copy");assert.equal(w.document.activeElement.value,"AI instructions");return true;};
    button.click(); await tick();
    assert.equal(button.title,"Copied!");
    w.document.execCommand=()=>false;
    button.click(); await tick();
    assert.match($("exchange-status").textContent,/Clipboard unavailable/);
    assert.equal(details.open,false);
});
