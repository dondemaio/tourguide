const {test,beforeEach} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

const source=fs.readFileSync("src/web/app.js","utf8");
let context, nodes, calls, responses, markers;
function node(tag="div"){
    return {tag,children:[],value:"",textContent:"",checked:false,disabled:false,
        append(...children){this.children.push(...children);},
        replaceChildren(...children){this.children=children;},
        setAttribute(){},removeAttribute(){}};
}
function record(id,status="new",hours=true){
    const location="8.6,47.4";
    return {index:0,status,message:"",review_signature:"signed-"+id,record:{
        id:"destination-"+id,name:"Bakery "+id,location,draft:true,provider_ids:{osm:"node/"+id},
        coordinates:{latitude:47.4,longitude:8.6,location},opening_hours:hours?[{days:["mon"],times:["08:00-18:00"]}]:[]
    }};
}
function run(code){return vm.runInContext(code,context);}
const click=id=>nodes.get(id).onclick();
const change=(i,checked)=>{const check=nodes.get("discovery-results").children[i].children[0].children[0];check.checked=checked;check.onchange();};
const isSelected=i=>nodes.get("discovery-results").children[i].children[0].children[0].checked;

beforeEach(()=>{
    nodes=new Map();calls=[];responses=[];markers=[];
    const bounds={getSouth:()=>47.4,getWest:()=>8.6,getNorth:()=>47.5,getEast:()=>8.7};
    const map={createPane:()=>({style:{}}),getBounds:()=>bounds,getZoom:()=>13,setView(){}};
    const L={latLngBounds:()=>bounds,featureGroup:()=>({addTo(){return this;},clearLayers(){markers.length=0;}}),
        circleMarker(point){const marker={point,bindPopup(popup){this.popup=popup;return this;},addTo(){markers.push(this);return this;},setStyle(style){this.style=style;},openPopup(){}};return marker;}};
    const document={getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);},createElement:node};
    context=vm.createContext({document,L,mapStub:map,console,fetch:async(url,options)=>{
        calls.push({url,body:options?.body?JSON.parse(options.body):null});
        if(!responses.length)throw Error("Unexpected request");
        const response=responses.shift();
        return {ok:!response.error,status:response.error?502:200,headers:{get:name=>name==="X-Tourguide-Discovery-Truncated"&&response.truncated?"true":"false"},json:async()=>response.error?{detail:response.error}:response.candidates||response};
    }});
    vm.runInContext(source.slice(0,source.indexOf('$("saved-plan").onchange'))+source.slice(source.indexOf("function initializeDiscovery()")),context);
    run("map=mapStub;filterCatalog=()=>{};drawCatalogMarkers=()=>{};initializeDiscovery();");
});

test("successful searches accumulate stable OSM identities for the same criteria and replace when changed",async()=>{
    nodes.get("discovery-query").value=" Bakery ";
    responses.push([record(1),record(2)]);
    await click("discovery-search");
    assert.equal(calls[0].url,"/api/discovery/search");
    assert.deepEqual(calls[0].body,{query:"Bakery",bounds:[47.4,8.6,47.5,8.7],polygon:null});
    assert.equal(markers.length,2); // Draft discovery markers must remain visible.
    change(0,true);
    responses.push([record(2),record(3)]);
    await click("discovery-search");
    assert.equal(markers.length,3);
    assert.equal(isSelected(0),true);
    responses.push({error:"Overpass unavailable"});
    nodes.get("discovery-query").value="Cheese";
    await click("discovery-search");
    assert.equal(markers.length,3);
    assert.match(nodes.get("discovery-status").textContent,/Overpass unavailable/);
    responses.push([record(4)]);
    await click("discovery-search");
    assert.equal(markers.length,1);
    assert.equal(run("discoverySelected.size"),0);
    click("discovery-clear");
    assert.equal(markers.length,0);
});

test("discovery sends the entered spelling and normalizes only its accumulation key",async()=>{
    nodes.get("discovery-query").value="  Straße  ";
    responses.push([record(1)]);
    await click("discovery-search");
    assert.equal(calls[0].body.query,"Straße");
    change(0,true);
    nodes.get("discovery-query").value="straße";
    responses.push([record(2)]);
    await click("discovery-search");
    assert.equal(calls[1].body.query,"straße");
    assert.equal(markers.length,2);
    assert.equal(isSelected(0),true);
    nodes.get("discovery-query").value="Strasse";
    responses.push([record(3)]);
    await click("discovery-search");
    assert.equal(calls[2].body.query,"Strasse");
    assert.equal(markers.length,1);
    assert.equal(run("discoverySelected.size"),0);
    nodes.get("discovery-query").value="İstanbul";
    responses.push([record(4)]);
    await click("discovery-search");
    assert.equal(calls[3].body.query,"İstanbul");
});

test("selection synchronizes marker, checkbox and import and uses one batch across searches",async()=>{
    nodes.get("discovery-query").value="bakery";
    responses.push([record(1),record(2,"identical")]);
    await click("discovery-search");
    assert.equal(nodes.get("discovery-use-hours").disabled,true);
    const select=markers[0].popup.children.at(-1);
    select.onclick();
    assert.equal(isSelected(0),true);
    assert.equal(markers[0].style.color,"#a66a00");
    assert.equal(markers[1].popup.children.at(-1).disabled,true);
    select.onclick();
    assert.equal(isSelected(0),false);
    change(0,true);
    responses.push([record(3,"new",false)]);
    await click("discovery-search");
    change(2,true);
    nodes.get("discovery-use-hours").checked=true;
    responses.push([{...record(1),status:"added"},{...record(3),status:"rejected",message:"Now duplicate"}],[]);
    await click("discovery-import");
    const imports=calls.filter(call=>call.url==="/api/discovery/import");
    assert.equal(imports.length,1);
    assert.equal(imports[0].body.use_opening_hours,true);
    assert.deepEqual(imports[0].body.candidates.map(c=>c.index),[0,0]);
    assert.equal(calls.at(-1).url,"/api/destinations");
    assert.equal(run("discoverySelected.size"),0);
    assert.equal(nodes.get("discovery-import").disabled,true);
    assert.match(nodes.get("discovery-status").textContent,/1 imported; 1 rejected/);
});

test("custom search area is submitted and can be cleared independently of results",async()=>{
    nodes.get("discovery-query").value="bakery";
    run("discoveryArea=[{lat:47.4,lng:8.6},{lat:47.5,lng:8.6},{lat:47.4,lng:8.7}];");
    responses.push([record(1)]);
    await click("discovery-search");
    assert.deepEqual(calls[0].body.polygon,[[47.4,8.6],[47.5,8.6],[47.4,8.7]]);
    assert.equal(nodes.get("discovery-area-status").textContent,"Custom search area");
    click("discovery-area-clear");
    assert.equal(nodes.get("discovery-area-status").textContent,"Visible map area");
    assert.equal(markers.length,1);
});


test("country-wide capped searches show partial results and retain the warning until reset",async()=>{
    run("map.getBounds=()=>({getSouth:()=>45.5,getWest:()=>5.5,getNorth:()=>48.2,getEast:()=>11});");
    nodes.get("discovery-query").value="bakery";
    responses.push({candidates:[record(1)],truncated:true});
    await click("discovery-search");
    assert.deepEqual(calls[0].body.bounds,[45.5,5.5,48.2,11]);
    assert.equal(markers.length,1);
    assert.match(nodes.get("discovery-status").textContent,/500 provider matches/i);
    assert.match(nodes.get("discovery-count").textContent,/partial results/i);
    change(0,true);
    responses.push([record(2)]);
    await click("discovery-search");
    assert.equal(markers.length,2);
    assert.equal(isSelected(0),true);
    assert.match(nodes.get("discovery-count").textContent,/partial results/i);
    nodes.get("discovery-query").value="Cheese";
    responses.push([record(3)]);
    await click("discovery-search");
    assert.equal(markers.length,1);
    assert.doesNotMatch(nodes.get("discovery-count").textContent,/partial results/i);
    click("discovery-clear");
    assert.doesNotMatch(nodes.get("discovery-count").textContent,/partial results/i);
});
