"use strict";
const $ = id => document.getElementById(id);
let map, layer, markers, selected;
let catalogLayer, unresolvedCatalogCount=0;
const catalogMarkers = new Map(), candidateSelection = new Set();
let collisionFrame;
let lassoMode=false, lassoStroke=null, lassoOutline=null, lassoNavigation=[];
let discoveryLayer, discoveryAreaLayer, discoveryArea=null, discoveryQuery="", discoveryBusy=false, searchDrawing=false, discoveryTruncated=false;
const discoveries=new Map(), discoverySelected=new Set();
let suppressedPointer=null, suppressClickUntil=0;

function scheduleLabels() {
    cancelAnimationFrame(collisionFrame);
    collisionFrame = requestAnimationFrame(() => {
        if (!markers) return;
        const visible = [];
        markers.eachLayer(marker => {
            const tooltip = marker.getTooltip();
            const node = tooltip && tooltip.getElement();
            if (node && node.isConnected) visible.push({marker, node});
        });
        visible.sort((a, b) => Number(b.marker === selected) - Number(a.marker === selected));
        const occupied = [];
        for (const {marker, node} of visible) {
            const rect = node.getBoundingClientRect();
            const overlaps = occupied.some(other => rect.left < other.right + 4 && rect.right > other.left - 4 && rect.top < other.bottom + 4 && rect.bottom > other.top - 4);
            const show = marker === selected || !overlaps;
            node.style.visibility = show ? 'visible' : 'hidden';
            if (show) occupied.push(rect);
        }
    });
}

function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
}
async function request(url, options, onResponse) {
    const response = await fetch(url, options);
    if (response.status === 204) return null;
    let data;
    try { data = await response.json(); }
    catch (error) { throw new Error(`Unexpected server response (HTTP ${response.status})`); }
    if (!response.ok) {
        const error = new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
        error.issues = data.issues || (Array.isArray(data.detail) ? data.detail.map(i=>({field:i.loc.filter(p=>p!=="body" && p!=="plan").join("."),message:i.msg,severity:"error"})) : []);
        throw error;
    }
    onResponse?.(response);
    return data;
}
function post(url,body,onResponse) {
    return request(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)},onResponse);
}
function duration(seconds) {
    const minutes = Math.floor(seconds / 60);
    return Math.floor(minutes / 60) + "h " + (minutes % 60) + "m " + (seconds % 60) + "s";
}
function time(value, timezone) {
    return new Intl.DateTimeFormat("en-GB", {timeZone: timezone, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"}).format(new Date(value));
}
function coordinate(value) {
    if (typeof value !== "string") return null;
    const parts = value.split(",");
    if (parts.length !== 2 || parts.some(p => !p.trim())) return null;
    const [lon, lat] = parts.map(Number);
    return Number.isFinite(lon) && Number.isFinite(lat) && Math.abs(lon) <= 180 && Math.abs(lat) <= 90 ? [lat, lon] : null;
}
function initializeMap(settings) {
    if (!window.L) {
        $("map-note").textContent = "Map library unavailable. The itinerary still works.";
        return;
    }
    map = L.map("map").setView([47, 8], 7);
    L.control.scale({position:"bottomleft",metric:true,imperial:false}).addTo(map);
    L.tileLayer(settings.tile_url, {
        maxZoom: settings.max_zoom, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    }).addTo(map);
    layer = L.featureGroup().addTo(map);
    markers = L.markerClusterGroup ? L.markerClusterGroup({maxClusterRadius: 45, spiderfyOnMaxZoom: true, showCoverageOnHover: false}) : L.featureGroup();
    markers.addTo(map);
    // Keep planning markers clickable above calculated route markers, below popups.
    map.createPane("catalogMarkers").style.zIndex=625;
    catalogLayer = L.markerClusterGroup ? L.markerClusterGroup({maxClusterRadius:35,showCoverageOnHover:false,clusterPane:"catalogMarkers",iconCreateFunction:catalogClusterIcon}) : L.featureGroup();
    catalogLayer.addTo(map);
    map.on("moveend zoomend resize tooltipopen", scheduleLabels);
    markers.on("animationend spiderfied unspiderfied", scheduleLabels);
    initializeLasso();
    initializeDiscovery();
}
function setLassoMode(enabled) {
    if (!map) return;
    if (enabled===lassoMode) return;
    if (enabled && (busy || (!working && !searchDrawing) || (searchDrawing && discoveryBusy))) {searchDrawing=false;return;}
    lassoMode=enabled;
    const container=map.getContainer();
    container.classList.toggle("lasso-active",enabled);
    $("lasso-toggle").setAttribute("aria-pressed",String(enabled&&!searchDrawing));
    $("lasso-toggle").textContent=enabled&&!searchDrawing?"Cancel drawing":"Draw selection";
    if($("discovery-draw")) {
        $("discovery-draw").setAttribute("aria-pressed",String(enabled&&searchDrawing));
        $("discovery-draw").textContent=enabled&&searchDrawing?"Cancel drawing":"Draw search area";
    }
    if(enabled) {
        if(!searchDrawing && !map.hasLayer(catalogLayer)) {$("show-catalog").checked=true;catalogLayer.addTo(map);}
        map.stop();
        map.closePopup();
        lassoNavigation=[map.dragging,map.touchZoom,map.doubleClickZoom,map.scrollWheelZoom,map.boxZoom,map.keyboard].filter(h=>h?.enabled());
        lassoNavigation.forEach(h=>h.disable());
        $("lasso-status").textContent=searchDrawing?"Press and drag to outline a search area.":"Press and drag to outline an area; release to select.";
    } else {
        if(lassoStroke) {
            const id=lassoStroke.id;lassoStroke=null;
            suppressedPointer=id;suppressClickUntil=Date.now()+1000;
            if(container.hasPointerCapture(id)) container.releasePointerCapture(id);
        }
        if(lassoOutline) {lassoOutline.remove();lassoOutline=null;}
        $("lasso-status").textContent="Drawing cancelled.";
        lassoNavigation.forEach(h=>h.enable());lassoNavigation=[];
        searchDrawing=false;
    }
}
function initializeLasso() {
    const container=map.getContainer();
    map.on("movestart zoomstart resize",()=>{if(lassoMode)setLassoMode(false);});
    const stop=e=>{e.preventDefault();e.stopImmediatePropagation();};
    const point=e=>{const p=map.mouseEventToContainerPoint(e);const size=map.getSize();return L.point(Math.max(0,Math.min(size.x,p.x)),Math.max(0,Math.min(size.y,p.y)));};
    // Leaflet can defer zoomstart until an animation begins, or omit it at zoom limits.
    container.addEventListener("click",e=>{if(lassoMode && e.target.closest(".leaflet-control-zoom"))setLassoMode(false);},true);
    container.addEventListener("click",e=>{if(suppressClickUntil>Date.now() && e.detail!==0){stop(e);suppressClickUntil=0;}},true);
    container.addEventListener("pointerup",e=>{if(e.pointerId===suppressedPointer){suppressClickUntil=Date.now()+1000;suppressedPointer=null;}},true);
    container.addEventListener("pointerdown",e=>{
        suppressedPointer=null;suppressClickUntil=0;
        if(!lassoMode || e.target.closest(".leaflet-control")) return;
        stop(e);
        if(lassoStroke || !e.isPrimary || e.button!==0) return;
        lassoStroke={id:e.pointerId,points:[point(e)]};
        container.setPointerCapture(e.pointerId);
        lassoOutline=L.polyline([], {color:"#805500",weight:3,dashArray:"5 4",interactive:false}).addTo(map);
    },true);
    container.addEventListener("pointermove",e=>{
        if(!lassoStroke || e.pointerId!==lassoStroke.id) return;
        stop(e);
        const p=point(e),points=lassoStroke.points;
        if(p.distanceTo(points.at(-1))<4) return;
        if(points.length>=999) {setLassoMode(false);$("lasso-status").textContent="Outline too complex; draw a shorter outline.";return;}
        points.push(p);
        lassoOutline.setLatLngs(points.map(p=>map.containerPointToLatLng(p)));
    },true);
    container.addEventListener("pointerup",e=>{
        if(!lassoStroke || e.pointerId!==lassoStroke.id) return;
        stop(e);
        const points=lassoStroke.points;
        points.push(point(e));
        const polygon=LassoGeometry.validate(points);
        let count=0;
        const drawingSearch=searchDrawing;
        if(polygon && drawingSearch) {
            discoveryArea=polygon.map(p=>map.containerPointToLatLng(p));
            if(discoveryAreaLayer) discoveryAreaLayer.remove();
            discoveryAreaLayer=L.polygon(discoveryArea,{color:"#7040a0",interactive:false}).addTo(map);
            $("discovery-area-status").textContent="Custom search area";
            $("discovery-area-clear").disabled=false;
        } else if(polygon && !busy && working) {
            const planned=plannedDestinationIds();
            const filters=mapFilterState();
            const bounds={minX:Math.min(...polygon.map(p=>p.x)),maxX:Math.max(...polygon.map(p=>p.x)),minY:Math.min(...polygon.map(p=>p.y)),maxY:Math.max(...polygon.map(p=>p.y))};
            for(const record of catalog) {
                const location=destinationPoint(record);
                if(!location || planned.has(record.id) || !matchesMapFilters(record,planned,filters)) continue;
                const projected=map.latLngToContainerPoint(location);
                if(projected.x>=bounds.minX && projected.x<=bounds.maxX && projected.y>=bounds.minY && projected.y<=bounds.maxY && LassoGeometry.contains(polygon,projected)) {candidateSelection.add(record.id);count++;}
            }
            updateCandidates();
        }
        setLassoMode(false);
        searchDrawing=false;
        $("lasso-status").textContent=drawingSearch?(polygon?"Search area set.":"Invalid search outline."):polygon?count+" eligible destinations inside outline. Selection updated.":"Invalid outline: draw a larger, non-crossing polygon.";
        suppressedPointer=null;suppressClickUntil=Date.now()+1000;
    },true);
    const cancel=e=>{if(lassoStroke && e.pointerId===lassoStroke.id){setLassoMode(false);$("lasso-status").textContent="Drawing cancelled.";}};
    container.addEventListener("pointercancel",cancel,true);
    container.addEventListener("lostpointercapture",cancel,true);
    document.addEventListener("keydown",e=>{if(lassoMode && e.key==="Escape"){setLassoMode(false);$("lasso-status").textContent="Drawing cancelled.";}});
}
function mapFilterState() {
    return {query:$("map-search").value.trim().toLowerCase(),tag:$("candidate-tag").value,day:$("plan-date").value,open:$("map-open").checked,hidePlanned:$("map-hide-planned").checked};
}
function matchesMapFilters(record,planned,{query,tag,day,open,hidePlanned}=mapFilterState()) {
    return (!query || (record.name+" "+record.location).toLowerCase().includes(query)) &&
        (!tag || (record.tags||[]).includes(tag)) &&
        (!open || !day || hoursFor(record.opening_hours||[],day).length>0) &&
        (!hidePlanned || !planned.has(record.id));
}
function updateMapFilters(planned=plannedDestinationIds()) {
    if(!catalogLayer) return;
    const filters=mapFilterState();
    for(const record of catalog) {
        const marker=catalogMarkers.get(record.id);
        if(!marker) continue;
        const visible=matchesMapFilters(record,planned,filters);
        if(visible && !catalogLayer.hasLayer(marker)) catalogLayer.addLayer(marker);
        else if(!visible && catalogLayer.hasLayer(marker)) catalogLayer.removeLayer(marker);
    }
}
function candidateRows() {
    return catalog.filter(record=>candidateSelection.has(record.id));
}
function renderCandidates() {
    const body=$("candidate-list");
    const active=document.activeElement;
    const previous=Array.from(body.children);
    const focusedIndex=previous.findIndex(row=>row.contains(active));
    const focusedId=focusedIndex>=0?previous[focusedIndex].dataset.destinationId:null;
    const action=focusedIndex>=0?active.dataset.candidateAction:null;
    body.replaceChildren();
    const rows=candidateRows();
    for(const record of rows) {
        const row=element("tr","");row.dataset.destinationId=record.id;
        const name=element("button",record.name);name.type="button";name.className="candidate-name";name.dataset.candidateAction="name";
        name.onclick=()=>{
            if(lassoMode)return;
            const marker=catalogMarkers.get(record.id);
            if(!marker)return;
            if(!catalogLayer.hasLayer(marker)){
                $("map-search").value="";$("candidate-tag").value="";$("map-open").checked=false;$("map-hide-planned").checked=false;
                updateCandidates();
                $("lasso-status").textContent="Map filters reset to reveal selected destination.";
            }
            if(!map.hasLayer(catalogLayer)){$("show-catalog").checked=true;catalogLayer.addTo(map);}
            if(catalogLayer.zoomToShowLayer)catalogLayer.zoomToShowLayer(marker,()=>{if(!lassoMode && catalogLayer.hasLayer(marker))marker.openPopup();});
            else {map.setView(marker.getLatLng(),Math.max(map.getZoom(),14));marker.openPopup();}
        };
        const label=element("td","");label.append(name,element("div",record.location));
        if(record.tags?.length) label.append(element("div",record.tags.join(", ")));
        const day=$("plan-date").value;
        const actions=element("td","");
        const add=element("button","Add");add.type="button";add.disabled=busy||!working;add.onclick=()=>togglePlannedDestination(record.id);
        const remove=element("button","Deselect");remove.type="button";remove.disabled=busy||!working;remove.onclick=()=>toggleCandidate(record.id);
        add.className="candidate-add";remove.className="candidate-deselect";
        add.dataset.candidateAction="add";remove.dataset.candidateAction="deselect";
        add.setAttribute("aria-label","Add "+record.name+" to route");
        remove.setAttribute("aria-label","Deselect "+record.name);
        const buttons=element("div","");buttons.className="candidate-actions";buttons.append(add,remove);
        actions.append(buttons);
        row.append(label,element("td",day?(hoursFor(record.opening_hours||[],day).join(", ")||"Closed"):"Select date"),element("td",String(record.default_service_minutes??15)),actions);
        body.append(row);
    }
    if(action) {
        const index=rows.findIndex(record=>record.id===focusedId);
        const row=body.children[index>=0?index:Math.min(focusedIndex,rows.length-1)];
        const control=row?.querySelector('[data-candidate-action="'+action+'"]');
        const fallback=row?.querySelector('[data-candidate-action="name"]');
        const target=control&&!control.disabled?control:fallback||$("lasso-toggle");
        if(!target.disabled) target.focus();else $("map-search").focus();
    }
    $("candidate-count").textContent=rows.length?rows.length+" selected destinations":"Select destinations on the map or draw a lasso.";
}
function destinationPoint(record) {
    return record.draft ? null : discoveryPoint(record);
}
function discoveryPoint(record) {
    const c = record?.coordinates;
    if (!record?.location || !c || c.location !== record.location) return null;
    if (!Number.isFinite(c.latitude) || !Number.isFinite(c.longitude) || Math.abs(c.latitude)>90 || Math.abs(c.longitude)>180) return null;
    return [c.latitude,c.longitude];
}
function plannedDestinationIds() {
    return new Set((working?.stops || []).map(visit=>visit.destination_id));
}
function transferCandidates(ids) {
    if (busy || !working) return 0;
    const existing = plannedDestinationIds();
    const records=new Map(catalog.map(record=>[record.id,record]));
    let count = 0;
    for (const id of ids) {
        const record = records.get(id);
        if (!record || record.draft || !record.location || existing.has(id)) continue;
        working.stops.push({destination_id:id,service_minutes:record.default_service_minutes ?? 15});
        existing.add(id); count++;
    }
    if (count) {changed();renderEditor();}
    return count;
}
function togglePlannedDestination(id) {
    if (busy || !working || !catalogMarkers.has(id)) return false;
    const matches = working.stops.filter(visit=>visit.destination_id===id);
    if (!matches.length) return transferCandidates([id]) === 1;
    // Repeated visits can have different settings; remove them individually in the editor.
    if (matches.length !== 1) return false;
    working.stops.splice(working.stops.indexOf(matches[0]),1);
    changed(); renderEditor();
    return true;
}
function catalogClusterCounts(markers) {
    const counts={available:0,selected:0,planned:0};
    for (const marker of markers) counts[marker.candidateState || "available"]++;
    return counts;
}
function catalogClusterIcon(cluster) {
    const counts=catalogClusterCounts(cluster.getAllChildMarkers());
    const total=cluster.getChildCount();
    const selectedEnd=100*counts.selected/total;
    const plannedEnd=100*(counts.selected+counts.planned)/total;
    const label=total+" destinations: "+counts.available+" available, "+counts.selected+" selected, "+counts.planned+" in route";
    return L.divIcon({className:"catalog-cluster",iconSize:[38,38],html:
        '<div class="catalog-cluster-ring" title="'+label+'" aria-label="'+label+'" style="background:conic-gradient(#f4b942 0% '+selectedEnd+'%,#176b69 '+selectedEnd+'% '+plannedEnd+'%,#64748b '+plannedEnd+'% 100%)"><span>'+total+'</span></div>'});
}
function candidateIcon(id, planned) {
    return L.divIcon({className:"catalog-pin"+(planned.has(id)?" in-plan":candidateSelection.has(id)?" is-selected":""),iconSize:[18,18],iconAnchor:[9,9]});
}
function syncCatalogPopup(record, controls) {
    const count=(working?.stops || []).filter(visit=>visit.destination_id===record.id).length;
    const day=$("plan-date").value;
    controls.hours.textContent="Opening hours: "+(day ? hoursFor(record.opening_hours || [],day).join(", ") || "Closed" : "Select a planning date");
    controls.candidate.hidden=count>0;
    controls.candidate.textContent=candidateSelection.has(record.id)?"Deselect":"Select";
    controls.candidate.disabled=busy || !working || count>0;
    controls.action.textContent=count?"Remove from route":"Add to route";
    controls.action.disabled=busy || !working || count>1;
    controls.warning.hidden=count<=1;
}
function updateCandidates() {
    const activeControl=document.activeElement;
    const planned = plannedDestinationIds();
    for (const id of candidateSelection) if (planned.has(id) || !catalogMarkers.has(id)) candidateSelection.delete(id);
    const changedMarkers=[];
    let mappedPlanned=0;
    for (const [id, marker] of catalogMarkers) {
        const state = planned.has(id) ? "planned" : candidateSelection.has(id) ? "selected" : "available";
        if (state==="planned") mappedPlanned++;
        if (marker.candidateState !== state) {marker.candidateState=state;marker.setIcon(candidateIcon(id,planned));changedMarkers.push(marker);}
        if (marker.isPopupOpen()) marker.refreshCatalogPopup?.();
    }
    if (changedMarkers.length) catalogLayer?.refreshClusters?.(changedMarkers.filter(marker=>!catalogLayer.hasLayer || catalogLayer.hasLayer(marker)));
    const unresolved = unresolvedCatalogCount;
    $("catalog-map-status").textContent = catalogMarkers.size+" mapped · "+unresolved+" unresolved · "+candidateSelection.size+" selected · "+planned.size+" in route ("+mappedPlanned+" mapped). Gray: available · Gold: selected · Teal: in route. Cluster rings show the same proportions.";
    $("add-selected").disabled = busy || !working || !candidateSelection.size;
    $("clear-selection").disabled = busy || !candidateSelection.size;
    $("fit-catalog").disabled = !catalogMarkers.size;
    $("lasso-toggle").disabled=busy||!working||!catalogMarkers.size;
    if(busy && lassoMode) setLassoMode(false);
    if(map) {updateMapFilters(planned);
        $("map-open").disabled=!$("plan-date").value;
        const visible=catalogLayer.getLayers().length;
        $("fit-catalog").disabled=!visible;
        $("lasso-toggle").disabled=busy||!working||!visible;
        if(!visible && lassoMode && !searchDrawing)setLassoMode(false);
        $("catalog-map-status").textContent+=" "+visible+" match map filters.";
        renderCandidates();
        if((activeControl===$("add-selected")||activeControl===$("clear-selection")) && activeControl.disabled) ($("lasso-toggle").disabled?$("map-search"):$("lasso-toggle")).focus();
    }
}
function toggleCandidate(id) {
    if (busy || !working || plannedDestinationIds().has(id) || !catalogMarkers.has(id)) return;
    if (candidateSelection.has(id)) candidateSelection.delete(id);
    else candidateSelection.add(id);
    updateCandidates();
}
function drawCatalogMarkers() {
    if (!catalogLayer) {
        for(const id of ["fit-catalog","show-catalog","map-search","candidate-tag","map-open","map-hide-planned","lasso-toggle"]) $(id).disabled=true;
        $("catalog-map-status").textContent="Map unavailable; use the destination selector.";
        return;
    }
    catalogLayer.clearLayers(); catalogMarkers.clear();
    unresolvedCatalogCount=catalog.filter(d=>!d.draft && d.location && !destinationPoint(d)).length;
    const planned=plannedDestinationIds();
    for (const record of catalog) {
        const point=destinationPoint(record);
        if (!point) continue;
        const marker=L.marker(point,{pane:"catalogMarkers",icon:candidateIcon(record.id,planned),title:record.name,alt:record.name});
        marker.candidateState=planned.has(record.id)?"planned":candidateSelection.has(record.id)?"selected":"available";
        marker.bindTooltip(element("span",record.name));
        marker.bindPopup(()=>{
            const popup=element("div","");popup.className="catalog-popup";
            const hours=element("div","");
            const warning=element("div","Multiple visits — remove individual visits in the route editor.");
            const candidate=element("button","");
            const action=element("button","");
            candidate.type=action.type="button";
            candidate.onclick=()=>toggleCandidate(record.id);
            action.onclick=()=>{if(togglePlannedDestination(record.id)) marker.closePopup();};
            popup.append(element("strong",record.name),element("div",record.location),hours,
                element("div","Default visit: "+(record.default_service_minutes ?? 15)+" min"),warning,candidate,action);
            const sync=()=>syncCatalogPopup(record,{hours,warning,candidate,action});
            sync();
            marker.refreshCatalogPopup=()=>{
                const before=popup.getBoundingClientRect();
                sync();
                const after=popup.getBoundingClientRect();
                if(before.width!==after.width || before.height!==after.height) {
                    const leafletPopup=marker.getPopup();
                    const autoPan=leafletPopup.options.autoPan;
                    leafletPopup.options.autoPan=false;
                    try {leafletPopup.update();} finally {leafletPopup.options.autoPan=autoPan;}
                }
            };
            return popup;
        });
        catalogMarkers.set(record.id,marker);catalogLayer.addLayer(marker);
    }
    const tags=[...new Set(catalog.flatMap(record=>record.tags||[]))].sort();
    $("candidate-tag").replaceChildren(new Option("All tags",""),...tags.map(tag=>new Option(tag,tag)));
    updateCandidates();
}
function fitCatalog() {
    if (!map || !catalogLayer) return;
    setLassoMode(false);
    if (!map.hasLayer(catalogLayer)) {$("show-catalog").checked=true;catalogLayer.addTo(map);}
    const bounds=catalogLayer.getBounds();
    if(bounds.isValid()) map.fitBounds(bounds,{padding:[30,30],maxZoom:15});
}
function itineraryName(visit) {
    return visit.role === "start" ? "Start" : visit.role === "end" ? "End" : visit.name;
}
function display(data) {
    const route = data.route;
    $("totals").replaceChildren();
    $("visits").replaceChildren();
    $("omitted").replaceChildren();
    $("external").hidden = true;
    $("external").removeAttribute("href");
    if (layer) layer.clearLayers();
    if (markers) markers.clearLayers();
    selected = null;
    $("map-note").textContent = map ? (data.geometry_warning || "") : "Map library unavailable. The itinerary still works.";
    for (const [label, key] of [["Elapsed", "elapsed_seconds"], ["Travel", "travel_seconds"], ["Waiting", "waiting_seconds"], ["Service", "service_seconds"]]) {
        const card = element("div", label);
        card.append(element("strong", duration(route.totals[key])));
        $("totals").append(card);
    }
    if (layer && data.geometry) {
        try {
            L.geoJSON(data.geometry, {style: {color: "#176b69", weight: 5}}).addTo(layer);
        } catch {
            $("map-note").textContent = "Road geometry could not be displayed.";
        }
    }
    const groups = new Map();
    route.visits.forEach((visit, index) => {
        const point = coordinate(visit.resolved_location);
        if (!point) return;
        const key = point.join(",");
        if (!groups.has(key)) groups.set(key, {point, visits: []});
        groups.get(key).visits.push({visit, index});
    });
    if (markers) for (const group of groups.values()) {
        const names = [...new Set(group.visits.map(entry => entry.visit.name))];
        const label = group.visits.map(entry => entry.index + 1).join(" / ") + " — " + names.join(" / ") + (group.visits.length > 1 ? " (" + group.visits.map(entry => entry.visit.role).join(" / ") + ")" : "");
        const marker = L.marker(group.point, {title: label});
        marker.bindTooltip(element("span", label), {permanent: true, direction: "auto"});
        const popup = document.createElement("div");
        for (const {visit, index} of group.visits) popup.append(element("div", (index + 1) + ". " + visit.name + " — " + visit.role + " — " + visit.location));
        marker.bindPopup(popup);
        marker.on("click", () => {selected = marker; scheduleLabels();});
        group.marker = marker;
        markers.addLayer(marker);
    }
    route.visits.forEach((visit, index) => {
        const item = document.createElement("li");
        const title = element("button", itineraryName(visit));
        title.disabled = true;
        const point = coordinate(visit.resolved_location);
        if (markers && point) {
            const marker = groups.get(point.join(",")).marker;
            title.disabled = false;
            title.addEventListener("click", () => {
                selected = marker;
                const reveal = () => {marker.openPopup(); scheduleLabels();};
                if (markers.zoomToShowLayer) markers.zoomToShowLayer(marker, reveal);
                else {map.setView(point, Math.max(map.getZoom(), 14)); reveal();}
            });
        }
        item.append(title, element("div", visit.location),
            element("div", "Arrival " + time(visit.arrival, route.timezone) + " · Service " + time(visit.service_start, route.timezone) + " · Departure " + time(visit.departure, route.timezone)),
            element("div", "Travel " + duration(visit.travel_seconds) + " · Wait " + duration(visit.waiting_seconds) + " · Visit " + duration(visit.service_seconds)));
        $("visits").append(item);
    });
    if (layer) {
        const bounds = layer.getBounds();
        bounds.extend(markers.getBounds());
        if (bounds.isValid()) map.fitBounds(bounds, {padding: [40, 40], maxZoom: 15});
        scheduleLabels();
    }
    for (const visit of route.omitted_visits || []) {
        const reason = visit.reason === "no_fitting_opening_window" ? "No fitting opening window" : "Not selected by solver";
        $("omitted").append(element("li", visit.name + " — " + reason + " (priority " + visit.priority + ")"));
    }
    if (!$("omitted").children.length) $("omitted").append(element("li", "None"));
    if (typeof data.rendering === "string") {
        try {
            const url = new URL(data.rendering);
            if (url.protocol === "https:" && ["www.google.com", "maps.google.com"].includes(url.hostname) && url.pathname.startsWith("/maps")) {
                $("external").href = url.href;
                $("external").hidden = false;
            }
        } catch {}
    }
}
function status(message, error = false) {
    $("status").textContent = message;
    $("status").classList.toggle("error", error);
}
async function calculate() {
    if (busy || !working) return;
    busy = true;
    if (catalogLayer) updateCandidates();
    clearTimeout(validationTimer); ++validationRevision;
    const controls = [$("save-plan"), ...$("editor").querySelectorAll("input,select,button,textarea")];
    const states = controls.map(n=>n.disabled);
    controls.forEach(n=>n.disabled=true);
    $("calculate").disabled = true;
    status("");
    $("result-state").textContent = "Validating route…";
    try {
        const plan = readEditor();
        const snapshot = JSON.stringify(plan);
        const check = await request("/api/plans/validate", {method:"POST",headers:{"Content-Type":"application/json"},body:snapshot});
        showIssues(check.issues);
        if (!check.feasible) return;
        $("result-state").textContent = "Calculating route…";
        const data = await request("/api/routes", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(plan)});
        display(data);
        calculated = fingerprint(plan);
        updateState();
        status(["Route calculated · " + data.route.timezone + " · " + data.route.solver_status, ...check.issues.map(i=>i.message)].join("\n"));
    } catch (error) {
        if(error.issues?.length) showIssues(error.issues);
        else status("Calculation failed: " + error.message + ". Any displayed result is from the previous calculation.", true);
    } finally {
        busy = false;
        updateState();
        controls.forEach((n,i)=>n.disabled=states[i]);
        $("calculate").disabled = false;
        if (catalogLayer) updateCandidates();
    }
}

let catalog = [], saved = [], active = null, working = null, dirty = false, baseline = "", calculated = null;
const clone = value => JSON.parse(JSON.stringify(value));
function fingerprint(value) {
    return JSON.stringify(value, (key, v) => v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])) : v);
}
let busy = false;
function field(parent, label, value, change, type = "text") {
    const wrapper = element("label", label + " ");
    const input = document.createElement("input");
    input.type = type;
    if (type === "checkbox") input.checked = value;
    else input.value = value ?? "";
    input.addEventListener("input", () => {
        change(type === "checkbox" ? input.checked : type === "number" ? input.valueAsNumber : input.value);
        changed();
    });
    wrapper.append(input);
    parent.append(wrapper, document.createTextNode(" "));
    return input;
}
function updateState() {
    const snapshot = $("plan-date").value ? fingerprint(working) : null;
    dirty = fingerprint([$("plan-name").value, working, $("plan-date").value]) !== baseline;
    $("dirty-state").textContent = !active ? "Not saved" : dirty ? "Unsaved changes" : "Saved";
    $("result-state").textContent = calculated === null ? "No calculation yet" : calculated === snapshot ? "Results up to date" : "Results outdated";
}
function changed() { if(working) {updateState(); scheduleValidation();} }
function showWeekday() {
    const date = $("plan-date").value;
    $("weekday").textContent = date ? new Intl.DateTimeFormat("en", {weekday:"long",timeZone:"UTC"}).format(new Date(date+"T12:00Z")) : "";
}
function hoursFor(rules, day) {
    if (!day) return [];
    const date = new Date(day+"T12:00Z");
    const weekday = ["sun","mon","tue","wed","thu","fri","sat"][date.getUTCDay()];
    const matching = rules.filter(r => r.days?.some(d => d.toLowerCase().slice(0,3) === weekday));
    const exception = rules.find(r => r.date && r.date <= day && day <= (r.end_date ?? r.date));
    const recurring = matching.filter(r => r.week_of_month === Math.ceil(date.getUTCDate()/7));
    return (exception ? exception.times : (recurring.length ? recurring : matching.filter(r => r.week_of_month === undefined)).flatMap(r => r.times)).slice().sort();
}
function allowDiscard() {
    return !dirty || confirm("Discard unsaved route changes?");
}
function blankPlan() {
    const day = new Date().toLocaleDateString("sv-SE");
    return {date:day, timezone:"Europe/Zurich", start:{location:"",departure_time:"08:00"}, end:{location:"",latest_arrival_time:"18:00"}, stops:[]};
}
function choose(key, preserveCandidates=false) {
    const record = saved.find(p => p.id === key);
    active = record?.id ?? null;
    working = clone(record?.plan ?? blankPlan());
    if (!preserveCandidates) {candidateSelection.clear();setLassoMode(false);$("lasso-status").textContent="";}
    $("plan-name").value = record?.name ?? "";
    if (![...$("timezone").options].some(o=>o.value===working.timezone)) $("timezone").append(new Option(working.timezone,working.timezone));
    $("timezone").value = working.timezone;
    $("saved-plan").value = active ?? "";
    $("plan-date").value = working.date;
    showWeekday();
    baseline = fingerprint([$("plan-name").value, working, $("plan-date").value]);
    renderEditor();
    updateState();
    status(record ? "Plan loaded. Calculate to update results." : "New unsaved plan.");
    scheduleValidation();
}
function clockPicker(parent,label,value,change,key,allowMidnight=false) {
    const control=field(parent,label,value,change);
    control.dataset.field=key;
    attachClockPicker(control,allowMidnight);
    return control;
}
function customizationBadges(visit) {
    const badges=[];
    if(visit.required===false) {
        const priority=visit.priority??3;
        badges.push(["Optional (Prio "+priority+")","Optional visit, priority "+priority]);
    }
    if(visit.opening_hours!==undefined) {
        const times=hoursFor(visit.opening_hours,$("plan-date").value);
        badges.push(["Custom hours",times.length ? times.join(", ") : "Closed"]);
    }
    return badges;
}
const expandedVisits = new WeakMap();
function renderEditor() {
    const endpoints = $("endpoints");
    endpoints.replaceChildren();
    for (const role of ["start", "end"]) {
        const node = working[role];
        const row = document.createElement("fieldset");
        row.dataset.field=role;
        row.append(element("legend", role === "start" ? "Start" : "End"));
        const location = field(row, "Location", node.location, v => {node.location = v; delete node.name;});
        location.dataset.field = role+".location";
        location.disabled = role === "end" && !!working.same_start_location;
        const select = document.createElement("select");
        select.append(new Option("Use catalog location…", ""));
        for (const d of catalog.filter(d => !d.draft && d.location)) select.append(new Option(d.name, d.id));
        select.onchange = () => {
            const d = catalog.find(d => d.id === select.value);
            if (d) {node.location = d.location; node.name = d.name; changed(); renderEditor();}
        };
        select.disabled = location.disabled;
        row.append(select);
        const key = role === "start" ? "departure_time" : "latest_arrival_time";
        clockPicker(row, role === "start" ? "Departure time" : "Arrival deadline", node[key], v => {
            node[key]=v;
        }, role+"."+key);
        if (role === "end") {
            field(row,"Same location as start",!!working.same_start_location,v => {if(v) working.same_start_location=true; else delete working.same_start_location; renderEditor();},"checkbox");
        }
        endpoints.append(row);
    }
    const visits = $("visit-editor");
    visits.replaceChildren();
    $("hours-heading").textContent = ($("weekday").textContent.slice(0,3) || "") + " · Opening hours";
    working.stops.forEach((visit, i) => {
        const row = document.createElement("tr");
        row.dataset.field = "stops."+i;
        const cells = Array.from({length:5},()=>document.createElement("td"));
        row.append(...cells);
        const [destination,hoursCell,durationCell,settings,actions] = cells;
        const d = catalog.find(d => d.id === visit.destination_id);
        destination.append(element("strong", d?.name ?? visit.destination_id + " (missing)"));
        if(d?.location) destination.append(element("div",d.location));
        const minutes=field(durationCell, "", visit.service_minutes ?? 0, v => {visit.service_minutes = v;}, "number");
        minutes.min=0;minutes.max=1440;minutes.step="any";minutes.dataset.field="stops."+i+".service_minutes";
        minutes.setAttribute("aria-label","Visit duration for "+(d?.name ?? visit.destination_id));
        hoursCell.append(element("span",hoursFor(d?.opening_hours ?? [], $("plan-date").value).join(", ") || "Closed"));
        const menu = document.createElement("details");
        menu.className="visit-customizations";
        menu.open=expandedVisits.get(visit) ?? false;
        const summary=element("summary","…");
        const badges=document.createElement("span");
        badges.className="customization-badges";
        for(const [label,title] of customizationBadges(visit)) {
            const badge=element("span",label);
            badge.className="customization-badge "+(label==="Custom hours" ? "customization-hours" : "customization-optional");
            badge.title=title;
            badges.append(badge);
        }
        summary.append(badges);
        menu.append(summary);
        menu.addEventListener("toggle",()=>{if(menu.isConnected) expandedVisits.set(visit,menu.open);});
        const panel=document.createElement("div");
        panel.className="customization-panel";
        menu.append(panel);
        settings.append(menu);
        const line=()=>{const n=document.createElement("div");n.className="customization-line";panel.append(n);return n;};
        const optionalLine=line(), hoursLine=line();
        field(optionalLine,"Optional visit",visit.required===false,v=>{
            if(v) {visit.required=false;visit.priority=3;}
            else {delete visit.required;delete visit.priority;}
            expandedVisits.set(visit,true);renderEditor();
        },"checkbox");
        const p=document.createElement("select");
        for(let priority=1;priority<=5;priority++) {
            p.append(new Option(String(priority),String(priority)));
        }
        p.value=String(visit.priority??3);
        p.dataset.field="stops."+i+".priority";
        p.setAttribute("aria-label","Priority (1 highest, 5 lowest)");
        p.title="1 = highest, 5 = lowest";
        p.disabled=visit.required!==false;
        p.addEventListener("change",()=>{
            visit.priority=Number(p.value);
            const badge=summary.querySelector(".customization-optional");
            if(badge) {
                badge.textContent="Optional (Prio "+visit.priority+")";
                badge.title="Optional visit, priority "+visit.priority;
            }
            changed();
        });
        optionalLine.append(p);
        field(hoursLine,"Override opening hours",visit.opening_hours!==undefined,v=>{
            if(v) visit.opening_hours=[{date:$("plan-date").value,times:hoursFor(d?.opening_hours??[],$("plan-date").value)}];
            else delete visit.opening_hours;
            expandedVisits.set(visit,true);renderEditor();
        },"checkbox");
        if (visit.opening_hours !== undefined) {
            const day = $("plan-date").value;
            const intervals = hoursFor(visit.opening_hours,day);
            const box = document.createElement("div");
            box.dataset.field="stops."+i+".opening_hours";
            box.append(element("strong","Custom hours"));
            const set = () => {visit.opening_hours=[{date:day,times:intervals}]; const badge=summary.querySelector(".customization-hours"); if(badge) badge.title=intervals.join(", ") || "Closed"; changed();};
            intervals.forEach((range,j)=>{
                const [start,end]=range.split("-");
                clockPicker(box,"From",start,v=>{intervals[j]=v+"-"+intervals[j].split("-")[1];set();},box.dataset.field);
                clockPicker(box,"To",end,v=>{intervals[j]=intervals[j].split("-")[0]+"-"+v;set();},box.dataset.field,true);
                const del=element("button","Remove interval");del.onclick=()=>{intervals.splice(j,1);set();renderEditor();};box.append(del);
            });
            const add=element("button","Add interval");add.onclick=()=>{intervals.push("09:00-10:00");set();renderEditor();};
            box.append(add);panel.append(box);
        }
        const remove = element("button", "×");
        remove.className="remove-visit";
        remove.title="Remove visit";
        remove.setAttribute("aria-label","Remove "+(d?.name ?? visit.destination_id));
        remove.onclick = () => {working.stops.splice(i, 1); changed(); renderEditor();};
        actions.append(remove);
        visits.append(row);
    });
    $("delete-plan").disabled = !active;
    $("duplicate-plan").disabled = !working;
    if (catalogLayer) updateCandidates();
}
function validClockTimestamp(value) {
    return /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:Z|[+-]\d{2}:\d{2})?$/.test(value);
}
function readEditor() {
    const plan = clone(working);
    const errors=[];

    document.querySelectorAll("[aria-invalid=true]").forEach(n=>n.removeAttribute("aria-invalid"));
    const invalid=(key,message)=>{document.querySelector("[data-field=\""+key+"\"]")?.setAttribute("aria-invalid","true");errors.push(message);};
    if (!$("plan-date").value) invalid("date","Select a plan date");
    for(const role of ["start","end"]){
        if(!(role==="end" && plan.same_start_location) && !plan[role].location.trim()) invalid(role+".location",role+" location is required");
        const key=role==="start"?"departure_time":"latest_arrival_time";
        if(!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(plan[role][key])) invalid(role+"."+key,"Enter a valid "+role+" time");
    }
    if(plan.start.departure_time>plan.end.latest_arrival_time) invalid("end.latest_arrival_time","Arrival deadline precedes departure");
    plan.stops.forEach((v,i)=>{if(typeof v.service_minutes !== "undefined" && (typeof v.service_minutes !== "number" || !Number.isFinite(v.service_minutes) || v.service_minutes<0 || v.service_minutes>1440)) invalid("stops."+i+".service_minutes","Invalid visit duration");});
    if(errors.length) throw new Error(errors.join("; "));
    plan.timezone = $("timezone").value.trim();
    for (const visit of plan.stops) {
        if (visit._hours !== undefined) {
            if (visit._hours.trim()) visit.opening_hours = JSON.parse(visit._hours);
            else delete visit.opening_hours;
            delete visit._hours;
        }
    }
    return plan;
}
function filterCatalog() {
    const q = $("destination-search").value.toLowerCase();
    $("destination-choice").replaceChildren();
    for (const d of catalog.filter(d => !d.draft && d.location && (d.name+" "+d.location).toLowerCase().includes(q)))
        $("destination-choice").append(new Option(d.name, d.id));
}
async function refreshPlans() {
    saved = await request("/api/plans");
    $("saved-plan").replaceChildren(new Option("Unsaved plan", ""));
    for (const p of saved) $("saved-plan").append(new Option(p.name, p.id));
}
function showIssues(issues) {
    document.querySelectorAll(".visit-warning,[aria-invalid=true]").forEach(n=>{n.classList.remove("visit-warning");n.removeAttribute("aria-invalid");});
    for (const issue of issues) {
        const fields = [...document.querySelectorAll("[data-field]")];
        const targets = fields.filter(n=>n.dataset.field===issue.field || n.dataset.field.startsWith(issue.field+"."));
        if(!targets.length) {const parent=fields.filter(n=>issue.field.startsWith(n.dataset.field+".")).sort((a,b)=>b.dataset.field.length-a.dataset.field.length)[0];if(parent) targets.push(parent);}
        for(const target of targets) {
        if(target) {
            if(issue.severity==="warning") target.classList.add("visit-warning");
            else target.setAttribute("aria-invalid","true");
        }
        }
    }
    status(issues.map(i=>i.message).join("\n"),issues.some(i=>i.severity==="error"));
}
let validationTimer, validationRevision=0;
function scheduleValidation() {
    clearTimeout(validationTimer);
    const revision=++validationRevision;
    if (busy || !working) return;
    validationTimer=setTimeout(async()=>{
        try {
            const plan=readEditor();
            const result=await request("/api/plans/validate",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(plan)});
            if(!busy && revision===validationRevision) showIssues(result.issues);
        } catch(error) {
            if(!busy && revision===validationRevision) editorError(error);
        }
    },350);
}
function editorError(error) { if(error.issues?.length) showIssues(error.issues); else status(error.message,true); }
async function mutate(action) {
    if (busy || !working) return;
    busy = true;
    if (catalogLayer) updateCandidates();
    clearTimeout(validationTimer); ++validationRevision;
    const buttons = [$("save-plan"), ...$("editor").querySelectorAll("button, input, select, textarea")];
    const states = buttons.map(b => b.disabled);
    buttons.forEach(b => b.disabled = true);
    $("calculate").disabled = true;
    try {await action();} catch (error) {editorError(error);}
    finally {busy = false; buttons.forEach((b,i) => b.disabled = states[i]); $("delete-plan").disabled = !active; $("calculate").disabled = false; scheduleValidation();if(catalogLayer) updateCandidates();}
}
function changeDate() {
    if (!working || busy) return;
    setLassoMode(false);
    const day=$("plan-date").value;
    if(!day) {showWeekday();changed();if(catalogLayer) updateCandidates();return;}
    const old=working.date;
    for(const visit of working.stops) if(visit.opening_hours !== undefined) visit.opening_hours=[{date:day,times:hoursFor(visit.opening_hours,old)}];
    working.date=day;
    showWeekday();changed();renderEditor();
}
$("saved-plan").onchange = () => {
    if (!busy && allowDiscard()) choose($("saved-plan").value);
    else $("saved-plan").value = active ?? "";
};
$("new-plan").onclick = () => {if (!busy && allowDiscard()) choose("");};
$("duplicate-plan").onclick = () => {
    if (busy || !working) return;
    active = null;
    setLassoMode(false);
    $("lasso-status").textContent="";
    candidateSelection.clear();
    $("saved-plan").value = "";
    $("plan-name").value += " (copy)";
    changed(); renderEditor();
};
$("delete-plan").onclick = () => {
    if (busy || !active || !confirm("Delete saved plan?")) return;
    mutate(async () => {await request("/api/plans/"+encodeURIComponent(active), {method:"DELETE"}); await refreshPlans(); choose(saved[0]?.id);});
};
$("save-plan").onclick = () => mutate(async () => {
    const result = await request("/api/plans"+(active ? "/"+encodeURIComponent(active) : ""), {
        method: active ? "PUT" : "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({name:$("plan-name").value, plan:readEditor()})
    });
    await refreshPlans(); choose(result.id,true); status("Saved.");
});
$("destination-search").oninput = filterCatalog;
$("add-visit").onclick = () => {
    if (busy || !working) return;
    const id = $("destination-choice").value;
    if (id) {working.stops.push({destination_id:id, service_minutes:catalog.find(d=>d.id===id)?.default_service_minutes ?? 15}); changed(); renderEditor();}
};
$("timezone").oninput = () => {if (!working || busy) return; working.timezone=$("timezone").value;changed();};
$("plan-date").onchange = changeDate;
$("plan-name").oninput = changed;
window.addEventListener("beforeunload", event => {if (dirty) {event.preventDefault(); event.returnValue = "";}});
$("lasso-toggle").onclick=()=>{if(lassoMode && searchDrawing)setLassoMode(false);setLassoMode(!lassoMode);};
for(const id of ["map-search","candidate-tag","map-open","map-hide-planned"]) $(id).oninput=()=>{setLassoMode(false);updateCandidates();};
$("show-catalog").onchange=()=>{
    setLassoMode(false);
    if(!map || !catalogLayer) return;
    if($("show-catalog").checked) catalogLayer.addTo(map);
    else map.removeLayer(catalogLayer);
};
$("fit-catalog").onclick=fitCatalog;
$("clear-selection").onclick=()=>{if(busy)return;candidateSelection.clear();$("lasso-status").textContent="";updateCandidates();};
$("add-selected").onclick=()=>{if(busy || !working)return;const ids=[...candidateSelection];candidateSelection.clear();if(!transferCandidates(ids)) updateCandidates();};
$("calculate").addEventListener("click", calculate);
(async () => {
    initializeMap(await request("/api/map-config"));
    const zones = await request("/api/timezones");
    $("timezone").replaceChildren(...zones.map(zone=>new Option(zone,zone)));
    catalog = await request("/api/destinations");
    filterCatalog();
    await refreshPlans();
    choose(saved[0]?.id);
    drawCatalogMarkers();
    fitCatalog();
    $("calculate").disabled = false;
    $("save-plan").disabled = false;
})().catch(error => status("Could not load plans: "+error.message, true));

function initializeDiscovery() {
    map.createPane("discoveryMarkers").style.zIndex=630;
    discoveryLayer=L.featureGroup().addTo(map);
    const status=message=>{$("discovery-status").textContent=message;};
    const controls=new Map();
    const statusNames={new:"New",identical:"Already saved",conflict:"Provider ID already saved",potential_duplicate:"Possible duplicate",duplicate_in_import:"Possible duplicate in search",added:"Imported",rejected:"Import rejected"};
    function setSelected(key,selected) {
        if(discoveryBusy || discoveries.get(key)?.status!=="new")return;
        if(selected && discoverySelected.size>=500) {status("Import at most 500 discoveries at a time.");sync();return;}
        if(selected)discoverySelected.add(key);else discoverySelected.delete(key);
        $("discovery-use-hours").checked=false;
        sync();
    }
    function render() {
        discoveryLayer.clearLayers();
        controls.clear();
        $("discovery-results").replaceChildren();
        for(const [key,candidate] of discoveries) {
            const record=candidate.record, point=discoveryPoint(record);
            if(!point)continue;
            const row=element("div","");
            row.className="discovery-row";
            const header=element("div","");
            header.className="discovery-row-header";
            const check=element("input","");
            check.type="checkbox";
            check.setAttribute("aria-label","Select "+record.name+" for import");
            check.onchange=()=>setSelected(key,check.checked);
            const name=element("button",record.name);
            name.type="button";name.className="discovery-name";
            header.append(check,name,element("span",statusNames[candidate.status]||candidate.status));
            const details=element("details","");
            const hours=record.opening_hours||[];
            const hoursText=hours.length?hours.map(rule=>rule.days.join(", ")+" "+rule.times.join(", ")).join("; "):"No supported opening hours; import as draft.";
            details.append(element("summary","Details"),element("p",record.location));
            if(record.notes)details.append(element("p",record.notes));
            details.append(element("p",hoursText));
            if(record.website)details.append(element("p",record.website));
            if(candidate.message)details.append(element("p",candidate.message));
            row.append(header,details);
            $("discovery-results").append(row);
            const popup=element("div","");
            popup.append(element("strong",record.name),element("p",record.location),element("p",statusNames[candidate.status]||candidate.status));
            if(record.notes)popup.append(element("p",record.notes));
            popup.append(element("p",hoursText));
            if(candidate.message)popup.append(element("p",candidate.message));
            const select=element("button","Select for import");
            select.type="button";
            select.onclick=()=>setSelected(key,!discoverySelected.has(key));
            popup.append(select);
            const marker=L.circleMarker(point,{pane:"discoveryMarkers",radius:8,weight:2,fillOpacity:.8}).bindPopup(popup).addTo(discoveryLayer);
            name.onclick=()=>{map.setView(point,Math.max(map.getZoom(),14));marker.openPopup();};
            controls.set(key,{check,select,marker});
        }
        sync();
    }
    function sync(){
        for(const id of ["discovery-search","discovery-draw","discovery-clear","discovery-query"]) $(id).disabled=discoveryBusy;
        $("discovery-area-clear").disabled=discoveryBusy||!discoveryArea;
        $("discovery-area-status").textContent=discoveryArea?"Custom search area":"Visible map area";
        $("discovery-import").disabled=discoveryBusy||!discoverySelected.size;
        $("discovery-count").textContent=discoveries.size+" results · "+discoverySelected.size+" selected"+(discoveryTruncated?" · Partial results (search limit reached)":"");
        const hasHours=[...discoverySelected].some(key=>discoveries.get(key)?.record?.opening_hours?.length);
        $("discovery-use-hours").disabled=discoveryBusy||!hasHours;
        if(!hasHours)$("discovery-use-hours").checked=false;
        for(const [key,{check,select,marker}] of controls) {
            const available=discoveries.get(key)?.status==="new";
            const selected=discoverySelected.has(key);
            check.checked=selected;
            check.disabled=select.disabled=discoveryBusy||!available;
            select.textContent=selected?"Deselect":"Select for import";
            const color=selected?"#a66a00":available?"#7040a0":"#777";
            marker.setStyle({color,fillColor:color});
        }
    }
    async function execute(message,action){
        if(discoveryBusy||busy)return;
        if(lassoMode)setLassoMode(false);
        discoveryBusy=true;sync();status(message);
        try{await action();}catch(error){status(error.message);}
        finally{discoveryBusy=false;render();}
    }
    $("discovery-search").onclick=()=>execute("Searching map data…",async()=>{
        const query=$("discovery-query").value.trim().replace(/\s+/g," ");
        if(!query)throw Error("Enter a search term.");
        // Normalize only the accumulation key, never the provider search term.
        const criteria=query.toLowerCase();
        const bounds=discoveryArea?L.latLngBounds(discoveryArea):map.getBounds();
        let truncated=false;
        const results=await post("/api/discovery/search",{query,bounds:[bounds.getSouth(),bounds.getWest(),bounds.getNorth(),bounds.getEast()],polygon:discoveryArea?discoveryArea.map(p=>[p.lat,p.lng]):null},
            response=>{truncated=response.headers.get("X-Tourguide-Discovery-Truncated")==="true";});
        if(criteria!==discoveryQuery){discoveries.clear();discoverySelected.clear();discoveryTruncated=false;}
        discoveryQuery=criteria;
        discoveryTruncated=discoveryTruncated||truncated;
        $("discovery-use-hours").checked=false;
        for(const candidate of results){
            const key=candidate.record?.provider_ids?.osm;
            if(!key)continue;
            discoveries.set(key,candidate);
            if(candidate.status!=="new")discoverySelected.delete(key);
        }
        const invalid=results.filter(candidate=>!discoveryPoint(candidate.record)).length;
        status(results.length+" results in this area."+(truncated?" Limited to the first 500 provider matches; refine the term or search a smaller area for more complete results.":"")+(invalid?" "+invalid+" invalid results omitted.":"")+" Purple: new · Gold: selected · Gray: existing or unavailable.");
    });
    $("discovery-query").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();$("discovery-search").click();}};
    $("discovery-draw").onclick=()=>{
        if(discoveryBusy||busy)return;
        const cancelling=lassoMode&&searchDrawing;
        if(lassoMode)setLassoMode(false);
        if(!cancelling){searchDrawing=true;setLassoMode(true);}
    };
    $("discovery-area-clear").onclick=()=>{
        if(lassoMode&&searchDrawing)setLassoMode(false);
        discoveryArea=null;if(discoveryAreaLayer)discoveryAreaLayer.remove();discoveryAreaLayer=null;
        sync();
    };
    $("discovery-clear").onclick=()=>{
        if(lassoMode&&searchDrawing)setLassoMode(false);
        discoveries.clear();discoverySelected.clear();discoveryQuery="";discoveryTruncated=false;
        $("discovery-use-hours").checked=false;render();status("Discovery results cleared.");
    };
    $("discovery-import").onclick=()=>execute("Importing selected discoveries…",async()=>{
        const candidates=[...discoverySelected].map(key=>discoveries.get(key));
        const results=await post("/api/discovery/import",{candidates,use_opening_hours:$("discovery-use-hours").checked});
        let added=0,rejected=0;
        for(const result of results){
            const key=result.record?.provider_ids?.osm;
            if(!key)continue;
            discoveries.set(key,result);discoverySelected.delete(key);
            if(result.status==="added")added++;else rejected++;
        }
        $("discovery-use-hours").checked=false;
        const message=added+" imported; "+rejected+" rejected.";
        status(message);
        try{catalog=await request("/api/destinations");filterCatalog();drawCatalogMarkers();}
        catch(error){status(message+" Catalog refresh failed: "+error.message);}
    });
    sync();
}
