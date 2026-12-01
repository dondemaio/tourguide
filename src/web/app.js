"use strict";
const $ = id => document.getElementById(id);
let map, layer, markers, selected;
let collisionFrame;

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
async function request(url, options) {
    const response = await fetch(url, options);
    if (response.status === 204) return null;
    const data = await response.json();
    if (!response.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
    }
    return data;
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
function initializeMap() {
    if (!window.L) {
        $("map-note").textContent = "Map library unavailable. The itinerary still works.";
        return;
    }
    map = L.map("map").setView([47, 8], 7);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    }).addTo(map);
    layer = L.featureGroup().addTo(map);
    markers = L.markerClusterGroup ? L.markerClusterGroup({maxClusterRadius: 45, spiderfyOnMaxZoom: true, showCoverageOnHover: false}) : L.featureGroup();
    markers.addTo(map);
    map.on("moveend zoomend resize tooltipopen", scheduleLabels);
    markers.on("animationend spiderfied unspiderfied", scheduleLabels);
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
        const title = element("button", visit.name + " (" + visit.role + ")");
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
function previewPlan(plan) {
    const destinations = catalog;
    const byId = new Map(destinations.map(record => [record.id, record]));
    const preview = $("preview");
    preview.replaceChildren();
    const endpoint = (role, node) => element("li", role + ": " + (node.name || node.location) + " — " + node.location + " — " + (Array.isArray(node.time_window) ? node.time_window.join(" to ") : JSON.stringify(node.time_window)));
    preview.append(endpoint("Start", plan.start));
    for (const stop of plan.stops) {
        const record = byId.get(stop.destination_id);
        preview.append(element("li", (record ? record.name : stop.destination_id + " (missing destination)") + (record && record.location ? " — " + record.location : "") + " — " + (stop.service_minutes ?? 0) + " min — " + (stop.required === false ? "Optional (priority " + (stop.priority ?? 3) + ")" : "Required")));
    }
    preview.append(endpoint("End", plan.end));
    $("plan").textContent = plan.stops.length + " planned visits · " + plan.timezone + " · " + plan.start.time_window[0];
    return plan;
}
function status(message, error = false) {
    $("status").textContent = message;
    $("status").classList.toggle("error", error);
}
async function calculate() {
    $("calculate").disabled = true;
    status("Calculating route…");
    try {
        const plan = readEditor();
        previewPlan(plan);
        const data = await request("/api/routes", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(plan)});
        display(data);
        status("Route calculated · " + data.route.timezone + " · " + data.route.solver_status);
    } catch (error) {
        status("Calculation failed: " + error.message + ". Any displayed result is from the previous calculation.", true);
    } finally {
        $("calculate").disabled = false;
    }
}

let catalog = [], saved = [], active = null, working = null, dirty = false;
const clone = value => JSON.parse(JSON.stringify(value));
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
function changed() {
    dirty = true;
    status("Route definition changed. Any displayed result is from a previous calculation.");
}
function allowDiscard() {
    return !dirty || confirm("Discard unsaved route changes?");
}
function blankPlan() {
    const day = new Date().toLocaleDateString("sv-SE");
    return {timezone: "Europe/Zurich", start: {location: "", time_window: [day+"T08:00", day+"T08:00"]},
        end: {location: "", time_window: [day+"T18:00", day+"T23:00"]}, stops: []};
}
function choose(key) {
    const record = saved.find(p => p.id === key);
    active = record?.id ?? null;
    working = clone(record?.plan ?? blankPlan());
    $("plan-name").value = record?.name ?? "";
    $("timezone").value = working.timezone;
    $("saved-plan").value = active ?? "";
    dirty = false;
    renderEditor();
    previewPlan(working);
    status("Plan loaded. Calculate to update results.");
}
function renderEditor() {
    const endpoints = $("endpoints");
    endpoints.replaceChildren();
    for (const role of ["start", "end"]) {
        const node = working[role];
        const row = document.createElement("fieldset");
        row.append(element("legend", role === "start" ? "Start" : "End"));
        field(row, "Location", node.location, v => {node.location = v;});
        const select = document.createElement("select");
        select.append(new Option("Use catalog location…", ""));
        for (const d of catalog.filter(d => !d.draft && d.location)) select.append(new Option(d.name, d.id));
        select.onchange = () => {
            const d = catalog.find(d => d.id === select.value);
            if (d) {node.location = d.location; node.name = d.name; changed(); renderEditor();}
        };
        row.append(select);
        field(row, "Earliest (ISO)", node.time_window[0], v => {node.time_window[0] = v;});
        field(row, "Latest (ISO)", node.time_window[1], v => {node.time_window[1] = v;});
        if (role === "end") {
            const copy = element("button", "Use start location");
            copy.onclick = () => {node.location = working.start.location; delete node.name; changed(); renderEditor();};
            row.append(copy);
        }
        endpoints.append(row);
    }
    const visits = $("visit-editor");
    visits.replaceChildren();
    working.stops.forEach((visit, i) => {
        const row = document.createElement("fieldset");
        const d = catalog.find(d => d.id === visit.destination_id);
        row.append(element("legend", d?.name ?? visit.destination_id + " (missing)"));
        field(row, "Minutes", visit.service_minutes ?? 0, v => {visit.service_minutes = v;}, "number");
        field(row, "Required", visit.required !== false, v => {
            visit.required = v;
            if (v) delete visit.priority;
            renderEditor();
        }, "checkbox");
        if (visit.required === false) field(row, "Priority (1–5)", visit.priority ?? 3, v => {visit.priority = v;}, "number");
        const hours = document.createElement("textarea");
        hours.placeholder = "Opening-hours override (JSON; blank uses catalog)";
        hours.setAttribute("aria-label", "Opening-hours override");
        hours.value = visit.opening_hours === undefined ? "" : JSON.stringify(visit.opening_hours);
        hours.oninput = () => {visit._hours = hours.value; changed();};
        if (visit._hours !== undefined) hours.value = visit._hours;
        const remove = element("button", "Remove");
        remove.onclick = () => {working.stops.splice(i, 1); changed(); renderEditor();};
        row.append(hours, remove);
        visits.append(row);
    });
    $("delete-plan").disabled = !active;
    $("duplicate-plan").disabled = !working;
}
function readEditor() {
    const plan = clone(working);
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
function editorError(error) { $("editor-status").textContent = error.message; }
async function mutate(action) {
    const buttons = [...$("editor").querySelectorAll("button, input, select, textarea")];
    const states = buttons.map(b => b.disabled);
    buttons.forEach(b => b.disabled = true);
    $("calculate").disabled = true;
    try {await action();} catch (error) {editorError(error);}
    finally {buttons.forEach((b,i) => b.disabled = states[i]); $("delete-plan").disabled = !active; $("calculate").disabled = false;}
}
$("saved-plan").onchange = () => {
    if (allowDiscard()) choose($("saved-plan").value);
    else $("saved-plan").value = active ?? "";
};
$("new-plan").onclick = () => {if (allowDiscard()) choose("");};
$("duplicate-plan").onclick = () => {
    active = null;
    $("saved-plan").value = "";
    $("plan-name").value += " (copy)";
    changed(); renderEditor();
};
$("delete-plan").onclick = () => {
    if (!active || !confirm("Delete saved plan?")) return;
    mutate(async () => {await request("/api/plans/"+encodeURIComponent(active), {method:"DELETE"}); await refreshPlans(); choose(saved[0]?.id);});
};
$("save-plan").onclick = () => mutate(async () => {
    const result = await request("/api/plans"+(active ? "/"+encodeURIComponent(active) : ""), {
        method: active ? "PUT" : "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({name:$("plan-name").value, plan:readEditor()})
    });
    await refreshPlans(); choose(result.id); $("editor-status").textContent = "Saved.";
});
$("destination-search").oninput = filterCatalog;
$("add-visit").onclick = () => {
    const id = $("destination-choice").value;
    if (id) {working.stops.push({destination_id:id, service_minutes:15}); changed(); renderEditor();}
};
$("timezone").oninput = changed;
$("plan-name").oninput = changed;
window.addEventListener("beforeunload", event => {if (dirty) {event.preventDefault(); event.returnValue = "";}});
initializeMap();
$("calculate").addEventListener("click", calculate);
(async () => {
    catalog = await request("/api/destinations");
    filterCatalog();
    await refreshPlans();
    choose(saved[0]?.id);
    $("calculate").disabled = false;
})().catch(error => status("Could not load plans: "+error.message, true));
