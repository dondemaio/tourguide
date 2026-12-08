const {test,beforeEach} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

const source = fs.readFileSync("src/web/app.js", "utf8");
let context;
beforeEach(()=>{
const elements = new Map();
const document = {
    getElementById(id) {
        if (!elements.has(id)) elements.set(id, {value:"", textContent:"", setAttribute(){}, removeAttribute(){}});
        return elements.get(id);
    },
    querySelectorAll() { return []; },
    querySelector() { return null; }
};
context = vm.createContext({document, Intl, Date, console, clearTimeout(){}, setTimeout(){return 1;}});
// Evaluate the real editor functions without attaching browser event handlers or starting network requests.
vm.runInContext(source.slice(0, source.indexOf('$("saved-plan").onchange')), context);
});
function run(code) { return vm.runInContext(code, context); }
function setup() {
    run(`working = {date:"2026-12-03",timezone:"Europe/Zurich", start:{location:"A",departure_time:"08:00"}, end:{location:"B",latest_arrival_time:"19:00"}, stops:[]};
    $("plan-date").value="2026-12-03"; $("timezone").value=working.timezone;
    $("plan-name").value="Example"; active="a";
    baseline=fingerprint([$("plan-name").value,working,$("plan-date").value]); calculated=fingerprint(working);`);
}
test("unchanged valid endpoint timestamps pass editor validation", () => {
    setup();
    assert.equal(run("readEditor().start.departure_time"), "08:00");
    run('working.start.departure_time=""');
    assert.throws(()=>run("readEditor()"), /valid start time/);
});
test("dirty state reverts and result state ignores plan name", () => {
    setup();
    run('updateState()');
    assert.equal(run("dirty"), false);
    run('working.start.location="C"; updateState()');
    assert.equal(run("dirty"), true);
    assert.equal(run('$("result-state").textContent'), "Results outdated");
    run('working.start.location="A"; updateState()');
    assert.equal(run("dirty"), false);
    run('$("plan-name").value="Renamed"; updateState()');
    assert.equal(run("dirty"), true);
    assert.equal(run('$("result-state").textContent'), "Results up to date");
});
test("fingerprints ignore object key order but preserve array order", () => {
    assert.equal(run('fingerprint({a:1,b:2})'),run('fingerprint({b:2,a:1})'));
    assert.notEqual(run('fingerprint([1,2])'),run('fingerprint([2,1])'));
});
test("date exceptions override weekly hours", () => {
    assert.equal(run('JSON.stringify(hoursFor([{days:["Thu"],times:["08:00-12:00"]},{date:"2026-12-03",times:[]}],"2026-12-03"))'),"[]");
});

test("calculation progress survives preliminary validation", async () => {
    setup();
    run(`$("editor").querySelectorAll=()=>[];
    status=()=>{}; showIssues=()=>{}; display=()=>{};
    globalThis.clearTimeout=()=>{};
    request=async url=>{
        if(url==="/api/plans/validate") {
            if($("result-state").textContent!=="Validating route…") throw Error("Missing validation progress");
            return {feasible:true,issues:[]};
        }
        if($("result-state").textContent!=="Calculating route…") throw Error("Missing calculation progress");
        globalThis.calculationReached=true;
        return {route:{timezone:"Europe/Zurich",solver_status:"success"}};
    };`);
    await run("calculate()");
    assert.equal(run("calculationReached"),true);
    assert.equal(run('$("result-state").textContent'),"Results up to date");
    assert.equal(run("busy"),false);
});

 test("itinerary labels do not duplicate endpoint roles", () => {
    assert.equal(run('itineraryName({name:"start",role:"start"})'),"Start");
    assert.equal(run('itineraryName({name:"end",role:"end"})'),"End");
    assert.equal(run('itineraryName({name:"Museum",role:"visit"})'),"Museum");
});

test("rescheduling preserves wall-clock times and custom opening hours", () => {
    setup();
    run(`renderEditor=()=>{}; scheduleValidation=()=>{};
    working.start.departure_time="08:00";
    working.stops=[{destination_id:"a",opening_hours:[{date:"2026-12-03",times:["10:00-12:00"]}]}];
    $("plan-date").value="2027-07-01"; changeDate();`);
    assert.equal(run("working.start.departure_time"),"08:00");
    assert.equal(run("working.date"),"2027-07-01");
    assert.equal(run("working.stops[0].opening_hours[0].date"),"2027-07-01");
    assert.equal(run("working.stops[0].opening_hours[0].times[0]"),"10:00-12:00");
    assert.equal(run("dirty"),true);
});
test("clearing the date invalidates the editor and marks results outdated", () => {
    setup();
    run('$("plan-date").value=""; changeDate()');
    assert.throws(()=>run("readEditor()"),/Select a plan date/);
    assert.equal(run('$("result-state").textContent'),"Results outdated");
});

test("endpoint timestamps use unambiguous 24-hour times", () => {
    assert.equal(run('validClockTimestamp("2026-12-03T10:10")'),true);
    assert.equal(run('validClockTimestamp("2026-12-03T22:10")'),true);
    assert.equal(run('validClockTimestamp("2026-12-03T10:10 PM")'),false);
    assert.equal(run('validClockTimestamp("2026-12-03T25:10")'),false);
    assert.equal(run('validClockTimestamp("2026-12-03T10:70")'),false);
});

test("obsolete validation responses cannot overwrite newer feedback", async () => {
    setup();
    const original=run("scheduleValidation");
    run(`globalThis.pendingTimers=[]; globalThis.pendingRequests=[]; globalThis.feedback=[];
        clearTimeout=()=>{};
        globalThis.setTimeout=fn=>{pendingTimers.push(fn);return pendingTimers.length;};
        request=()=>new Promise(resolve=>pendingRequests.push(resolve));
        showIssues=issues=>feedback.push(issues);
        scheduleValidation();`);
    const first=run("pendingTimers.shift()()");
    run("scheduleValidation()");
    const second=run("pendingTimers.shift()()");
    run('pendingRequests[1]({issues:["new"]})');
    await second;
    run('pendingRequests[0]({issues:["old"]})');
    await first;
    assert.equal(run("JSON.stringify(feedback)"),'[["new"]]');
    context.scheduleValidation=original;
});

 test("customization badges display effective optional priority",()=>{
    setup();
    assert.equal(run("JSON.stringify(customizationBadges({}))"),"[]");
    assert.equal(run('JSON.stringify(customizationBadges({required:false,priority:1}).map(b=>b[0]))'),'["Optional (Prio 1)"]');
    assert.equal(run('JSON.stringify(customizationBadges({required:false}).map(b=>b[0]))'),'["Optional (Prio 3)"]');
    assert.equal(run('JSON.stringify(customizationBadges({required:false,priority:3,opening_hours:[]}).map(b=>b[0]))'),'["Optional (Prio 3)","Custom hours"]');
});

 test("date range overrides catalog hours inclusively",()=>{
    assert.equal(run('JSON.stringify(hoursFor([{days:["Thu"],times:["08:00-12:00"]},{date:"2026-12-02",end_date:"2026-12-03",times:[]}],"2026-12-03"))'),"[]");
    assert.equal(run('JSON.stringify(hoursFor([{date:"2026-12-02",end_date:"2026-12-04",times:["10:00-12:00"]}],"2026-12-03"))'),'["10:00-12:00"]');
});

test("planning map only uses valid address-bound regular destinations", () => {
    assert.equal(run('JSON.stringify(destinationPoint({location:"A",coordinates:{location:"A",latitude:47,longitude:8}}))'),"[47,8]");
    assert.equal(run('destinationPoint({draft:true,location:"A",coordinates:{location:"A",latitude:47,longitude:8}})'),null);
    assert.equal(run('destinationPoint({location:"B",coordinates:{location:"A",latitude:47,longitude:8}})'),null);
    assert.equal(run('destinationPoint({location:"A",coordinates:{location:"A",latitude:91,longitude:8}})'),null);
    assert.equal(run('destinationPoint({location:"A"})'),null);
});
test("candidate transfer preserves existing visits and avoids duplicates", () => {
    setup();
    run(`busy=false; changed=()=>{}; renderEditor=()=>{};
        catalog=[{id:"a",location:"A"},{id:"b",location:"B",default_service_minutes:25},{id:"c",location:"C",draft:true}];
        working.stops=[{destination_id:"a",service_minutes:45,required:false,priority:2}];`);
    assert.equal(run('transferCandidates(["a","b","b","c","missing"])'),1);
    assert.equal(run('JSON.stringify(working.stops)'),JSON.stringify([{destination_id:"a",service_minutes:45,required:false,priority:2},{destination_id:"b",service_minutes:25}]));
    run("busy=true");
    assert.equal(run('transferCandidates(["b"])'),0);
    run("busy=false");
});

test("direct map editing adds and removes a single visit without touching repeated visits", () => {
    setup();
    run(`busy=false; changed=()=>{}; renderEditor=()=>{};
        catalog=[{id:"a",location:"A",default_service_minutes:25}];
        catalogMarkers.set("a",{});`);
    assert.equal(run('togglePlannedDestination("a")'),true);
    assert.equal(run('working.stops[0].service_minutes'),25);
    assert.equal(run('togglePlannedDestination("a")'),true);
    assert.equal(run('working.stops.length'),0);
    run('working.stops=[{destination_id:"a",service_minutes:10},{destination_id:"a",service_minutes:20}]');
    assert.equal(run('togglePlannedDestination("a")'),false);
    assert.equal(run('working.stops.length'),2);
    run('busy=true');
    assert.equal(run('togglePlannedDestination("a")'),false);
    run('busy=false; catalogMarkers.clear()');
});

test("manual candidate selection is separate from planned visits", () => {
    setup();
    run(`busy=false; candidateSelection.clear(); catalogMarkers.clear();
        catalogMarkers.set("a",{}); catalogMarkers.set("b",{});
        globalThis.originalUpdateCandidates=updateCandidates;
        updateCandidates=()=>{};`);
    try {
        run('toggleCandidate("a")');
        assert.equal(run('candidateSelection.has("a")'),true);
        assert.equal(run('working.stops.length'),0);
        run('toggleCandidate("a")');
        assert.equal(run('candidateSelection.has("a")'),false);
        run('working.stops=[{destination_id:"b"}]; toggleCandidate("b")');
        assert.equal(run('candidateSelection.has("b")'),false);
        run('busy=true; toggleCandidate("a")');
        assert.equal(run('candidateSelection.has("a")'),false);
    } finally {
        run('busy=false; candidateSelection.clear(); catalogMarkers.clear(); updateCandidates=originalUpdateCandidates');
    }
});

test("open catalog popup synchronizes on external selection and plan changes", () => {
    setup();
    run(`busy=false; candidateSelection.clear(); catalogMarkers.clear();
        globalThis.popupRecord={id:"a",location:"A",opening_hours:[{date:"2026-12-03",times:["08:00-12:00"]}]};
        globalThis.popupControls={hours:{},warning:{},candidate:{},action:{}};
        globalThis.markerRefreshes=0;
        catalogMarkers.set("a",{candidateState:"selected",setIcon(){},isPopupOpen(){return true;},refreshCatalogPopup(){markerRefreshes++;syncCatalogPopup(popupRecord,popupControls);}});
        globalThis.L={divIcon:options=>options};
        candidateSelection.add("a"); updateCandidates();`);
    try {
        assert.equal(run("popupControls.candidate.textContent"),"Deselect");
        run("candidateSelection.clear(); updateCandidates()");
        assert.equal(run("popupControls.candidate.textContent"),"Select");
        run('working.stops=[{destination_id:"a"}]; updateCandidates()');
        assert.equal(run("popupControls.candidate.hidden"),true);
        assert.equal(run("popupControls.action.textContent"),"Remove from route");
        run('working.stops.push({destination_id:"a"}); updateCandidates()');
        assert.equal(run("popupControls.action.disabled"),true);
        assert.equal(run("popupControls.warning.hidden"),false);
        run('working.stops=[]; $("plan-date").value="2026-12-04"; busy=true; updateCandidates()');
        assert.equal(run("popupControls.hours.textContent"),"Opening hours: Closed");
        assert.equal(run("popupControls.action.disabled"),true);
        run("busy=false; updateCandidates()");
        assert.equal(run("popupControls.action.disabled"),false);
        assert.equal(run("popupControls.candidate.hidden"),false);
        assert.equal(run("popupControls.warning.hidden"),true);
    } finally {
        run("busy=false; candidateSelection.clear(); catalogMarkers.clear()");
    }
});

test("catalog clusters count mixed destination states", () => {
    assert.equal(run('JSON.stringify(catalogClusterCounts([{candidateState:"selected"},{candidateState:"planned"},{candidateState:"available"},{candidateState:"selected"},{}]))'),
        '{"available":2,"selected":2,"planned":1}');
});

test("cluster refresh targets changed markers even when catalog is hidden",()=>{
    setup();
    run(`globalThis.L={divIcon:options=>options};
        globalThis.refreshes=[];
        catalogLayer={refreshClusters:items=>refreshes.push(items.map(m=>m.id))};
        globalThis.makeMarker=id=>({id,candidateState:"available",setIcon(){},isPopupOpen(){return false;}});
        catalogMarkers.set("a",makeMarker("a"));catalogMarkers.set("b",makeMarker("b"));
        candidateSelection.add("a");candidateSelection.add("b");updateCandidates();`);
    assert.equal(run("JSON.stringify(refreshes)"),'[["a","b"]]');
    run("updateCandidates()");
    assert.equal(run("refreshes.length"),1);
    run("candidateSelection.clear();updateCandidates()");
    assert.equal(run("JSON.stringify(refreshes[1])"),'["a","b"]');
    run('candidateSelection.add("a");updateCandidates();working.stops=[{destination_id:"a"}];updateCandidates()');
    assert.equal(run('candidateSelection.has("a")'),false);
    assert.equal(run('catalogMarkers.get("a").candidateState'),"planned");
    assert.equal(run("JSON.stringify(refreshes[3])"),'["a"]');
    run('working.stops=[{destination_id:"b"}];updateCandidates()');
    assert.equal(run("JSON.stringify(refreshes[4])"),'["a","b"]');
});
test("saving preserves candidates but switching plans clears them",()=>{
    setup();
    run(`$("timezone").options=[{value:working.timezone}];
        renderEditor=()=>{};status=()=>{};scheduleValidation=()=>{};
        saved=[{id:"a",name:"Example",plan:working},{id:"b",name:"Other",plan:working}];
        candidateSelection.add("x");choose("a",true);`);
    assert.equal(run('candidateSelection.has("x")'),true);
    run('choose("b")');
    assert.equal(run("candidateSelection.size"),0);
});
test("popup distinguishes missing date from closed destination",()=>{
    setup();
    run('globalThis.controls={hours:{},candidate:{},action:{},warning:{}}; $("plan-date").value="";syncCatalogPopup({id:"a"},controls)');
    assert.equal(run("controls.hours.textContent"),"Opening hours: Select a planning date");
});

test("map filters combine name, tag, hours and route membership",()=>{
    setup();
    run(`globalThis.record={id:"a",name:"Museum",location:"Zurich",tags:["culture"],opening_hours:[{date:"2026-12-03",times:["10:00-12:00"]}]};
        $("map-search").value="zurich";$("candidate-tag").value="culture";$("map-open").checked=true;$("map-hide-planned").checked=true;`);
    assert.equal(run("matchesMapFilters(record,new Set())"),true);
    assert.equal(run('matchesMapFilters(record,new Set(["a"]))'),false);
    run('$("plan-date").value="2026-12-04"');
    assert.equal(run("matchesMapFilters(record,new Set())"),false);
    run('$("map-open").checked=false;$("candidate-tag").value="other"');
    assert.equal(run("matchesMapFilters(record,new Set())"),false);
    run('$("candidate-tag").value="";$("map-search").value="other"');
    assert.equal(run("matchesMapFilters(record,new Set())"),false);
});
test("selected list retains candidates hidden by map filters",()=>{
    setup();
    run('catalog=[{id:"a",name:"Museum"},{id:"b",name:"Other"}];candidateSelection.add("a");$("map-search").value="Other"');
    assert.equal(run("JSON.stringify(candidateRows().map(r=>r.id))"),'["a"]');
});

test("candidate table restores focus to surviving, next, previous and fallback controls",()=>{
    setup();
    run(`function fakeNode(tag) {
        return {tag,dataset:{},children:[],append(...nodes){this.children.push(...nodes);},
            replaceChildren(){this.children=[];},setAttribute(){},
            contains(node){return this===node||this.children.some(c=>c.contains(node));},
            querySelector(selector){return this.children.find(c=>selector.includes('"'+c.dataset.candidateAction+'"'))||
                this.children.map(c=>c.querySelector(selector)).find(Boolean);},
            focus(){document.activeElement=this;}};
    }
    element=(tag)=>fakeNode(tag);
    Object.assign($("candidate-list"),fakeNode("tbody"));
    $("lasso-toggle").focus=function(){document.activeElement=this;};
    catalog=[{id:"a",name:"A"},{id:"b",name:"B"},{id:"c",name:"C"}];
    candidateSelection.clear();for(const id of ["a","b","c"])candidateSelection.add(id);
    renderCandidates();
    $("candidate-list").children[1].querySelector('[data-candidate-action="deselect"]').focus();
    renderCandidates();`);
    assert.equal(run('$("candidate-list").children[1].contains(document.activeElement)'),true);
    run('candidateSelection.delete("b");renderCandidates()');
    assert.equal(run('$("candidate-list").children[1].contains(document.activeElement)'),true);
    assert.equal(run('document.activeElement.dataset.candidateAction'),"deselect");
    run('candidateSelection.delete("c");renderCandidates()');
    assert.equal(run('$("candidate-list").children[0].contains(document.activeElement)'),true);
    run('candidateSelection.delete("a");renderCandidates()');
    assert.equal(run('document.activeElement===$("lasso-toggle")'),true);
});

test("map filter updates remove and restore markers without clearing selection",()=>{
    setup();
    run(`catalog=[{id:"a",name:"Museum",location:"Zurich"},{id:"b",name:"Park",location:"Bern"}];
        catalogMarkers.set("a",{id:"a"});catalogMarkers.set("b",{id:"b"});
        globalThis.visibleMarkers=new Set(catalogMarkers.values());
        catalogLayer={hasLayer:m=>visibleMarkers.has(m),addLayer:m=>visibleMarkers.add(m),removeLayer:m=>visibleMarkers.delete(m)};
        candidateSelection.add("a");$("map-search").value="Bern";updateMapFilters();`);
    assert.equal(run("visibleMarkers.has(catalogMarkers.get('a'))"),false);
    assert.equal(run("candidateSelection.has('a')"),true);
    run('$("map-search").value="";updateMapFilters()');
    assert.equal(run("visibleMarkers.size"),2);
});

test("lasso pointer lifecycle selects eligible points and restores navigation",()=>{
    setup();
    context.LassoGeometry=require("../src/web/lasso-geometry.js");
    run(`globalThis.events={};globalThis.mapEvents={};globalThis.keys={};
    globalThis.container={classList:{toggle(){}},addEventListener(type,fn){(events[type]??=[]).push(fn);},setPointerCapture(id){this.capture=id;},hasPointerCapture(id){return this.capture===id;},releasePointerCapture(){this.capture=null;}};
    document.addEventListener=(type,fn)=>keys[type]=fn;
    globalThis.nav={on:true,enabled(){return this.on;},disable(){this.on=false;},enable(){this.on=true;}};
    globalThis.offNav={...nav,on:false};
    globalThis.L={point(x,y){return {x,y,distanceTo(p){return Math.hypot(x-p.x,y-p.y);}};},polyline(){return {addTo(){return this;},setLatLngs(){},remove(){}};}};
    map={getContainer:()=>container,on:(types,fn)=>types.split(" ").forEach(t=>mapEvents[t]=fn),hasLayer:()=>true,stop(){},closePopup(){},dragging:nav,keyboard:offNav,getSize:()=>({x:100,y:100}),mouseEventToContainerPoint:e=>e,containerPointToLatLng:p=>p,latLngToContainerPoint:p=>({x:p[1],y:p[0]})};
    catalog=["inside","filtered","planned","outside"].map((id,i)=>({id,name:id,location:id,tags:i===1?["other"]:["yes"],coordinates:{location:id,latitude:i===3?80:10,longitude:10}}));
    working.stops=[{destination_id:"planned"}];$("candidate-tag").value="yes";
    updateCandidates=()=>{};
    globalThis.emit=(type,x=0,y=0,id=1)=>{const e={x,y,pointerId:id,isPrimary:true,button:0,target:{closest:()=>null},preventDefault(){},stopImmediatePropagation(){}};for(const fn of events[type]||[])fn(e);};
    initializeLasso();setLassoMode(true);
    emit("pointerdown",0,0);emit("pointermove",20,0);emit("pointermove",90,90,2);emit("pointermove",20,20);emit("pointerup",0,20);`);
    assert.equal(run("JSON.stringify([...candidateSelection])"),'["inside"]');
    assert.equal(run("nav.on && !offNav.on && !lassoMode && !lassoStroke && !lassoOutline"),true);
    run('setLassoMode(true);emit("pointerdown",0,0);emit("pointerup",1,1)');
    assert.equal(run("candidateSelection.size"),1);
    run(`setLassoMode(true);for(const fn of events.click)fn({target:{closest:selector=>selector===".leaflet-control-zoom"},detail:0});`);
    assert.equal(run("!lassoMode && nav.on && !offNav.on"),true);
    for(const cancel of ['emit("pointercancel")','keys.keydown({key:"Escape"})','mapEvents.zoomstart()']){
        run('setLassoMode(true);emit("pointerdown",0,0);'+cancel);
        assert.equal(run("nav.on && !offNav.on && !lassoMode && !lassoStroke && !lassoOutline"),true);
        assert.equal(run("candidateSelection.size"),1);
    }
});
