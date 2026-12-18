const {test,beforeEach}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync("src/web/destinations.js","utf8");
let context,nodes;
function node(tag="div"){
    return {tag,children:[],value:"",textContent:"",dataset:{},checked:false,disabled:false,hidden:false,
        append(...children){this.children.push(...children);},
        replaceChildren(...children){this.children=children;},
        addEventListener(type,callback){this["on"+type]=callback;},setAttribute(){}};
}
const report={source_url:"https://shop.example/contact",retrieved_at:"2026-12-18T12:00:00+00:00",
    entity_name:"Example Bakery",warnings:["Unspecified weekdays remain unchanged"],
    proposals:[
        {field:"location",current:"Old address",proposed:"New address",evidence:'{"streetAddress":"New address"}'},
        {field:"opening_hours",day:"mon",current:["09:00-18:00"],proposed:["08:00-18:00"],evidence:"Mo 08:00-18:00"},
        {field:"opening_hours",day:"tue",current:["09:00-18:00"],proposed:[],evidence:"Tu off"}
    ]};
function run(code){return vm.runInContext(code,context);}
function select(index){const c=nodes.get("enrichment-results").children[index].children[0].children[0];c.checked=true;c.onchange();}
beforeEach(()=>{
    nodes=new Map();
    const document={getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);},createElement:node};
    context=vm.createContext({document,URL,console,report});
    vm.runInContext(source.slice(0,source.indexOf("try {\n    initializeExchange();")),context);
    run(`editorId="a";
        $("name").value="Example Bakery";$("website").value="https://shop.example/";
        $("location").value="Old address";$("draft").checked=true;
        $("provenance").value=JSON.stringify({original:"preserved"});
        $("hours").children=days.map(day=>({dataset:{day},times:["09:00-18:00"]}));
        globalThis.exception={date:"2026-12-25",times:[]};
        collectHours=()=>({valid:true,rules:[...$("hours").children.map(row=>({days:[row.dataset.day],times:row.times})),exception]});
        setSlots=(row,times)=>row.times=times;
        drawCoordinates=()=>{};
        validateForm=()=>true;
        coordinatePreview={location:"Old address",latitude:47.4,longitude:8.6};coordinateEdited=true;
        renderEnrichment(report,enrichmentSnapshot());`);
});

test("review has no preselected changes and accepting only one weekday preserves all other fields",()=>{
    assert.equal(nodes.get("enrichment-apply").disabled,true);
    assert.equal(run("dirty"),false);
    select(1);
    assert.equal(run("dirty"),false);
    run("applyEnrichment()");
    assert.equal(run("dirty"),true);
    assert.equal(run("scheduleEdited"),true);
    assert.equal(nodes.get("location").value,"Old address");
    assert.deepEqual(nodes.get("hours").children[0].times,["08:00-18:00"]);
    assert.equal(nodes.get("hours").children[1].times[0],"09:00-18:00");
    assert.equal(run("exception.date"),"2026-12-25");
    assert.equal(nodes.get("draft").checked,true);
    const provenance=JSON.parse(nodes.get("provenance").value);
    assert.equal(provenance.original,"preserved");
    assert.deepEqual(Object.keys(provenance.website_enrichment),["opening_hours.mon"]);
    assert.equal(provenance.website_enrichment["opening_hours.mon"].source_url,report.source_url);
    assert.equal(nodes.get("enrichment-review").hidden,true);
});

test("address acceptance invalidates coordinates and explicitly accepted closure removes only that weekday",()=>{
    select(0);select(2);
    run("applyEnrichment()");
    assert.equal(nodes.get("location").value,"New address");
    assert.equal(run("coordinatePreview"),null);
    assert.equal(run("coordinateEdited"),false);
    assert.equal(nodes.get("hours").children[1].times.length,0);
    assert.equal(nodes.get("hours").children[0].times[0],"09:00-18:00");
    assert.equal(nodes.get("draft").checked,true);
});

test("stale reviews are discarded without mutation, malformed provenance prevents partial application",()=>{
    select(0);
    nodes.get("website").value="https://other.example/";
    run("applyEnrichment()");
    assert.equal(nodes.get("location").value,"Old address");
    assert.match(nodes.get("enrichment-status").textContent,/Destination changed/);
    assert.equal(run("dirty"),false);
    run("renderEnrichment(report,enrichmentSnapshot())");
    select(0);select(1);
    nodes.get("provenance").value="{bad";
    run("applyEnrichment()");
    assert.equal(nodes.get("location").value,"Old address");
    assert.equal(nodes.get("hours").children[0].times[0],"09:00-18:00");
    assert.equal(run("dirty"),false);
});
