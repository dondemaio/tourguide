const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const {JSDOM}=require("jsdom");
const html=fs.readFileSync("src/web/destinations.html","utf8");
const script=fs.readFileSync("src/web/destinations.js","utf8");
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const response=(data,status=200)=>({ok:status<400,status,headers:{get:()=> "application/json"},json:async()=>data});
const initial={id:"bakery",name:"Example Bakery",website:"https://shop.example/",location:"Old address",draft:true,
    notes:"",opening_hours:[{days:["Mon"],times:["09:00-18:00"]},{days:["Tue"],times:["10:00-16:00"]},
        {date:"2026-12-25",times:[]},{days:["Sat"],week_of_month:1,times:["09:00-12:00"]}],
    coordinates:{location:"Old address",source:"manual",latitude:47.4,longitude:8.6},provenance:{existing:"keep"}};
const report={source_url:"https://shop.example/contact",retrieved_at:"2026-12-18T12:00:00+00:00",entity_name:"Example Bakery",
    warnings:["Unspecified weekdays remain unchanged"],proposals:[
        {field:"location",current:"Old address",proposed:"New address",evidence:'{"streetAddress":"New address"}'},
        {field:"opening_hours",day:"mon",current:["09:00-18:00"],proposed:["08:00-18:00"],evidence:"Mo 08:00-18:00"}]};
async function setup(t){
    const dom=new JSDOM(html,{runScripts:"outside-only",url:"https://tourguide.test/destinations",pretendToBeVisual:true});
    t.after(()=>dom.window.close());
    const w=dom.window,$=id=>w.document.getElementById(id);
    let catalog=JSON.parse(JSON.stringify(initial)),reviewResponse=response(report);
    const calls=[];
    w.scrollTo=()=>{};w.confirm=()=>true;w.attachClockPicker=()=>{};
    w.fetch=async(path,options={})=>{
        const body=options.body?JSON.parse(options.body):undefined;
        calls.push({path,method:options.method,body});
        if(path==="/api/map-config")return response({tile_url:"/tiles/{z}/{x}/{y}.png",max_zoom:19});
        if(path==="/api/destinations")return response([catalog]);
        if(path==="/api/destinations/preview-enrichment")return reviewResponse;
        if(path==="/api/destinations/duplicate-check")return response([]);
        if(path==="/api/destinations/bakery"&&options.method==="PUT"){catalog=body;return response(catalog);}
        throw Error("Unexpected request: "+path);
    };
    w.eval(script);await tick();
    $("records").querySelector("button[aria-label='Edit Example Bakery']").click();
    assert.equal($("editor-view").hidden,false);
    const click=async id=>{$(id).click();await tick();};
    const checks=()=>[...$("enrichment-results").querySelectorAll("input[type=checkbox]")];
    return {w,$,calls,click,checks,getCatalog:()=>catalog,setResponse:value=>{reviewResponse=value;}};
}

test("retrieve, accept selected, preserve exceptions and persist only on explicit save",async t=>{
    const {w,$,calls,click,checks,getCatalog}=await setup(t);
    await click("enrichment-retrieve");
    assert.equal($("location").value,"Old address");
    assert.equal($("enrichment-review").hidden,false);
    assert.deepEqual(checks().map(n=>n.checked),[false,false]);
    const preview=calls.find(c=>c.path==="/api/destinations/preview-enrichment");
    assert.equal(preview.body.opening_hours.length,7);
    assert.equal(preview.body.opening_hours.some(r=>r.date||r.week_of_month),false);
    checks()[0].click();checks()[1].click();await click("enrichment-apply");
    assert.equal($("location").value,"New address");
    assert.equal($("latitude").value,"");
    assert.equal($("draft").checked,true);
    assert.deepEqual(getCatalog(),initial);
    assert.equal(calls.some(c=>c.method==="PUT"),false);
    $("editor").dispatchEvent(new w.Event("submit",{bubbles:true,cancelable:true}));
    await tick();await tick();
    const saved=calls.find(c=>c.method==="PUT").body;
    assert.equal(saved.location,"New address");
    assert.equal(saved.draft,true);
    assert.equal(saved.coordinates,undefined);
    assert.deepEqual(saved.opening_hours.find(r=>r.days?.[0]==="Mon"&&!r.week_of_month).times,["08:00-18:00"]);
    assert.deepEqual(saved.opening_hours.find(r=>r.days?.[0]==="Tue"&&!r.week_of_month).times,["10:00-16:00"]);
    assert.deepEqual(saved.opening_hours.find(r=>r.date==="2026-12-25").times,[]);
    assert.deepEqual(saved.opening_hours.find(r=>r.week_of_month===1).times,["09:00-12:00"]);
    assert.equal(saved.provenance.existing,"keep");
    assert.equal(saved.provenance.website_enrichment.location.source_url,report.source_url);
});

test("failed retrieval clears review, and cancel leaves catalog unchanged",async t=>{
    const {$,calls,click,checks,setResponse,getCatalog}=await setup(t);
    await click("enrichment-retrieve");
    checks()[0].click();
    setResponse(response({detail:"Website unavailable"},502));
    await click("enrichment-retrieve");
    assert.equal($("enrichment-review").hidden,true);
    assert.match($("enrichment-status").textContent,/Website unavailable/);
    assert.equal($("location").value,"Old address");
    await click("cancel");
    assert.deepEqual(getCatalog(),initial);
    assert.equal(calls.some(c=>c.method==="PUT"),false);
});
