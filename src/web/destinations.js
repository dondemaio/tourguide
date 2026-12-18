"use strict";
const $ = id => document.getElementById(id);
let records = [], editing = null, busy = false, dirty = false, loaded = false;
let editorId = null, scheduleEdited = false;
let enrichmentReview = null;
let coordinatePreview = null, coordinateEdited = false, destinationMap = null, destinationMarker = null;
let catalogScroll = 0, returnRecord = null;
const days = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
const dayAliases = [
    ["mon", "monday"], ["tue", "tues", "tuesday"],
    ["wed", "wednesday"], ["thu", "thur", "thurs", "thursday"],
    ["fri", "friday"], ["sat", "saturday"], ["sun", "sunday"]
];
function normalizeDay(value) {
    return days[dayAliases.findIndex(aliases => aliases.includes(String(value).trim().toLowerCase()))];
}
function el(tag, value) { const n = document.createElement(tag); if (value !== undefined) n.textContent = value; return n; }
function button(label, action) { const n = el("button", label); n.type = "button"; n.addEventListener("click", action); return n; }
function notice(message, error = false) {
    if (!$("editor-view").hidden && error) {
        $("editor-error").textContent = message;
        return;
    }
    $("notice").textContent = message;
    $("notice").classList.toggle("error", error);
}
async function request(path, method = "GET", body) {
    const response = await fetch(path, {method, ...(body === undefined ? {} : {headers: {"Content-Type":"application/json"}, body: JSON.stringify(body)})});
    if (!response.ok) {
        let detail; try { detail = (await response.json()).detail; } catch {}
        throw new Error(typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : "HTTP " + response.status);
    }
    if (response.status === 204) return null;
    return response.headers.get("content-type")?.includes("application/json") ? response.json() : response.text();
}
async function run(action) {
    if (busy) return;
    busy = true;
    const controls = [...document.querySelectorAll("button,input,textarea,select")].filter(n => !n.disabled);
    controls.forEach(n => n.disabled = true);
    try { await action(); } catch (error) { notice(error.message, true); }
    finally { controls.forEach(n => n.disabled = false); busy = false; drawRecords(); if (!$("editor-view").hidden) validateName(); }
}
function destinationNotes(record) {
    return record?.notes ?? record?.provenance?.candidate?.notes ?? "";
}
function filtered() {
    const query = $("search").value.trim().toLocaleLowerCase();
    return records.filter(r => $("status-filter").value === "all" || ( $("status-filter").value === "draft") === !!r.draft).filter(r => [r.name,r.location,destinationNotes(r),...(r.tags || [])].join(" ").toLocaleLowerCase().includes(query))
        .sort((a,b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
}
function checkbox(checked, label, action) {
    const n = el("input"); n.type = "checkbox"; n.checked = checked; n.setAttribute("aria-label", label); n.addEventListener("change", () => action(n.checked)); return n;
}
function iconButton(label, path, action) {
    const n = button("", action);
    n.className = "icon-button" + (label.startsWith("Delete") ? " delete-icon" : "");
    n.title = label; n.setAttribute("aria-label", label);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS(svg.namespaceURI, "path");
    shape.setAttribute("d", path); svg.append(shape); n.append(svg); return n;
}
function websiteUrl(value) {
    if (!value?.trim()) return null;
    try {
        const url = new URL(value.trim());
        return ["http:", "https:"].includes(url.protocol) ? url.href : null;
    } catch { return null; }
}
function websiteCell(record) {
    const cell = el("td");
    const url = websiteUrl(record.website);
    if (url) {
        const link = el("a", record.website.trim());
        link.className = "website-link";
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.title = url;
        link.setAttribute("aria-label", "Open website for " + record.name + " in a new tab");
        cell.append(link);
    } else {
        cell.textContent = record.website ? "Invalid URL" : "—";
    }
    return cell;
}
function drawRecords() {
    const visible = filtered(); $("records").replaceChildren();
    for (const record of visible) {
        const row = el("tr"), name = el("td"), actions = el("td");
        name.append(el("strong",record.name)); if (record.draft) { const badge=el("small","Draft"); badge.className="draft-badge"; name.append(badge); }
        actions.className = "row-actions"; row.dataset.recordId = record.id;
        actions.append(iconButton("Edit " + record.name, "M12 20h9M16 4l4 4M4 16L16 4a2.8 2.8 0 0 1 4 4L8 20l-4 1z", () => openEditor(record)),
            iconButton("Delete " + record.name, "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7", () => remove(record)));
        for (const control of actions.children) control.disabled = busy;
        row.append(name,el("td",record.location || "Not specified"),websiteCell(record),el("td",(record.tags || []).join(", ")),actions); $("records").append(row);
    }
    $("count").textContent = loaded ? visible.length + " of " + records.length + " destinations" : "Catalog not loaded";
    if (!visible.length) {
        const row = el("tr"), cell = el("td", !loaded ? "Load the catalog using Refresh." : records.length ? "No matching destinations." : "No destinations yet.");
        cell.colSpan = 5; row.append(cell); $("records").append(row);
    }
}
async function refresh() {
    const data = await request("/api/destinations");
    if (!Array.isArray(data)) throw new Error("Unexpected destination list response");
    records = data; loaded = true; drawRecords();
}
function canDiscard() { return !dirty || confirm("Discard unsaved destination changes?"); }
function field(label, input) { const n = el("label",label); n.append(input); return n; }
function input(type, value) { const n = el("input"); n.type = type; n.value = value ?? ""; return n; }
function parseTime(value, end = false) {
    const raw = value.trim();
    let h, m;
    if (/^\d{1,2}$/.test(raw)) { h = Number(raw); m = 0; }
    else if (/^\d{3,4}$/.test(raw)) { h = Number(raw.slice(0,-2)); m = Number(raw.slice(-2)); }
    else if (/^\d{1,2}:\d{2}$/.test(raw)) [h,m] = raw.split(":").map(Number);
    else return null;
    if (m > 59 || h > 24 || (h === 24 && (!end || m))) return null;
    return h * 60 + m;
}
function clock(n) { return String(Math.floor(n/60)).padStart(2,"0")+":"+String(n%60).padStart(2,"0"); }
function slot(row, value = "") {
    const pair = el("span"); pair.className = "slot";
    const [a,b] = value.split("-");
    const from = input("text",a), to = input("text",b);
    attachClockPicker(from); attachClockPicker(to,true);
    from.setAttribute("aria-label","From"); to.setAttribute("aria-label","To");
    pair.append(from,el("span","–"),to,button("×",()=>{pair.remove();dirty=true;scheduleEdited=true;validateForm();}));
    for (const [control,end] of [[from,false],[to,true]]) control.addEventListener("blur",()=>{
        const n=parseTime(control.value,end); if(n!==null) control.value=clock(n);
        const values=readSlots(row);
        if(values.valid && values.entries.some((entry,index)=>entry.node !== row.querySelectorAll(".slot")[index])) for(const entry of values.entries) row.querySelector(".slots").append(entry.node);
        validateForm();
    });
    row.querySelector(".slots").append(pair);
    return from;
}
function readSlots(row) {
    const entries=[...row.querySelectorAll(".slot")].map(node=>{
        const [a,b]=node.querySelectorAll("input");
        const start=parseTime(a.value), end=parseTime(b.value,true);
        const valid=start!==null && end!==null && start<end;
        a.setAttribute("aria-invalid",String(!valid)); b.setAttribute("aria-invalid",String(!valid));
        return {node,start,end,valid};
    }).sort((a,b)=>a.start-b.start);
    return {entries,valid:entries.every(e=>e.valid)};
}
function setSlots(row,times) { row.querySelector(".slots").replaceChildren(); times.forEach(t=>slot(row,t)); }
function select(values,value) {
    const n=el("select"); for(const v of values){const o=el("option",String(v));o.value=v;n.append(o);} n.value=value;return n;
}
function selectedCopyRows(rows,targets,sourceDay) {
    const selectedDays=new Set(targets.filter(({control})=>control.checked).map(({day})=>day));
    return [...rows].filter(row=>row.dataset.kind==="weekly" && row.dataset.day!==sourceDay && selectedDays.has(row.dataset.day));
}
function displayDate(value) {
    return value ? value.split("-").reverse().join("/") : "";
}
function parseDisplayDate(value) {
    const raw=value.trim();
    const match=/^(\d{2})(\d{2})(\d{2}|\d{4})$/.exec(raw)
        || /^(\d{1,2})(?:\s*[/.\-]\s*|\s+)(\d{1,2})(?:\s*[/.\-]\s*|\s+)(\d{2}|\d{4})$/.exec(raw);
    if(!match || match[3]==="0000") return "";
    const year=match[3].length===2?"20"+match[3]:match[3];
    const iso=year+"-"+match[2].padStart(2,"0")+"-"+match[1].padStart(2,"0");
    const date=new Date(iso+"T00:00:00Z");
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0,10)===iso ? iso : "";
}
function dateField(value, end=false) {
    const control=input("text",displayDate(value));
    control.placeholder="dd/mm/yyyy";
    control.title="Date: dd/mm/yyyy, e.g. 241226 or 24 12 26";
    control.className="exception-date"+(end?" exception-end-date":"");
    const wrapper=el("span");
    wrapper.className="formatted-date";
    const picker=input("date",value);
    picker.className="native-date-picker";
    picker.setAttribute("aria-label",end?"Choose end date":"Choose start date");
    control.setAttribute("aria-label",end?"End date (dd/mm/yyyy)":"Start date (dd/mm/yyyy)");
    const calendar=el("span","▦");
    calendar.className="date-calendar";
    calendar.setAttribute("aria-hidden","true");
    const trigger=el("span");
    trigger.className="date-picker-trigger";
    trigger.append(calendar,picker);
    control.addEventListener("input",()=>{picker.value=parseDisplayDate(control.value);});
    const normalize=()=>{const iso=parseDisplayDate(control.value);if(iso)control.value=displayDate(iso);};
    control.addEventListener("blur",normalize);
    control.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();normalize();}});
    const sync=()=>{
        control.value=displayDate(picker.value);
        control.dispatchEvent(new Event("input",{bubbles:true}));
    };
    picker.addEventListener("input",sync);
    picker.addEventListener("change",sync);
    picker.addEventListener("click",()=>{
        if(typeof picker.showPicker==="function") {
            try { picker.showPicker(); } catch {}
        }
    });
    wrapper.append(control,trigger);
    return wrapper;
}
function scheduleRow(kind, rule={}) {
    const row=el("div");row.className="schedule-row";row.dataset.kind=kind;
    const heading=el("div");heading.className="schedule-heading";
    if(kind==="weekly"){row.dataset.day=rule.day;heading.append(el("strong",rule.day));}
    else if(kind==="recurring"){
        const day=select(days,rule.day || days[0]),week=select([1,2,3,4,5],rule.week_of_month || 1);
        day.className="exception-day";week.className="exception-week";heading.append(field("Weekday",day),field("Week of month",week));
    } else {const date=dateField(rule.date);const end=dateField(rule.end_date,true);heading.append(field("From",date),field("To (optional)",end));}
    const slots=el("div");slots.className="slots";
    const actions=el("div");actions.className="schedule-actions";
    actions.append(button("+",()=>{const control=slot(row);dirty=true;scheduleEdited=true;validateForm();control.focus();}));
    if(kind==="weekly") {
        const copy=el("details");const summary=el("summary","Copy to…");copy.append(summary);
        const targets=days.filter(day=>day!==rule.day).map(day=>{
            const control=input("checkbox",day);
            control.autocomplete="off";
            const label=el("label");
            label.className="copy-target-day";
            label.append(control,document.createTextNode(day));
            copy.append(label);
            return {day,control};
        });
        copy.append(button("Weekdays",()=>targets.forEach(({day,control})=>control.checked=days.indexOf(day)<5)),button("All days",()=>targets.forEach(({control})=>control.checked=true)),button("Apply",()=>{
            const source=readSlots(row);if(!source.valid)return;
            const times=source.entries.map(e=>clock(e.start)+"-"+clock(e.end));
            const selected=selectedCopyRows($("hours").children,targets,rule.day);
            if(selected.some(r=>r.querySelector(".slot") && JSON.stringify(readSlots(r).entries.map(e=>clock(e.start)+"-"+clock(e.end)))!==JSON.stringify(times)) && !confirm("Replace existing opening hours on selected days?"))return;
            selected.forEach(r=>setSlots(r,times));copy.open=false;dirty=true;scheduleEdited=true;validateForm();
        }));actions.append(copy);
    } else actions.append(button("Remove",()=>{row.remove();dirty=true;scheduleEdited=true;validateForm();}));
    const message=el("div");message.className="schedule-message";
    row.append(heading,slots,actions,message);setSlots(row,rule.times || []);return row;
}
function fillHours(rules) {
    for(const id of ["hours","recurring","dates"]) $(id).replaceChildren();
    for(const day of days) $("hours").append(scheduleRow("weekly",{day,times:rules.filter(r=>!r.date && !r.week_of_month && r.days.some(d=>normalizeDay(d)===day)).flatMap(r=>r.times)}));
    const recurring = new Map();
    for(const rule of rules) {
        if(rule.date) $("dates").append(scheduleRow("date",rule));
        else if(rule.week_of_month) {
            for(const day of new Set(rule.days.map(normalizeDay))) {
                const key = JSON.stringify([day, rule.week_of_month]);
                if(!recurring.has(key)) recurring.set(key,{day,week_of_month:rule.week_of_month,times:[]});
                recurring.get(key).times.push(...rule.times);
            }
        }
    }
    for(const rule of recurring.values()) $("recurring").append(scheduleRow("recurring",rule));
}
function collectHours() {
    let valid=true;const rules=[],keys=new Set(),dateRanges=[];
    for(const row of document.querySelectorAll(".schedule-row")){
        const {entries,valid:complete}=readSlots(row),message=row.querySelector(".schedule-message");
        message.replaceChildren();let error=!complete;
        if(!complete)message.append(el("span","Enter a valid start and end (start before end)."));
        if(complete){
            if(!entries.length)message.append(el("span","Closed"));
            const merged=[];let adjacent=false,overlap=false;
            for(const e of entries){const last=merged.at(-1);if(last && e.start<=last.end){if(e.start<last.end)overlap=true;else adjacent=true;last.end=Math.max(last.end,e.end);}else merged.push({start:e.start,end:e.end});}
            if(overlap || adjacent){error=overlap;message.append(el("span",overlap?"Intervals overlap.":"Intervals are adjacent."),button("Merge intervals",()=>{setSlots(row,merged.map(e=>clock(e.start)+"-"+clock(e.end)));dirty=true;scheduleEdited=true;validateForm();}));}
        }
        const times=complete?entries.map(e=>clock(e.start)+"-"+clock(e.end)):[];
        let rule;
        if(row.dataset.kind==="weekly")rule={days:[row.dataset.day],times};
        else if(row.dataset.kind==="recurring")rule={days:[row.querySelector(".exception-day").value],week_of_month:Number(row.querySelector(".exception-week").value),times};
        else {rule={date:parseDisplayDate(row.querySelector(".exception-date").value),times};const rawEnd=row.querySelector(".exception-end-date").value.trim();const end=parseDisplayDate(rawEnd);
            if(end)rule.end_date=end;
            if(!rule.date || (rawEnd && !end)){error=true;message.append(el("span","Enter valid dates (e.g. 24/12/2026, 241226 or 24 12 26)."));}
            else if(end && end<rule.date){error=true;message.append(el("span","End date precedes start date."));}
            else {
                const last=end||rule.date;
                if(dateRanges.some(([a,b])=>rule.date<=b && a<=last)){error=true;message.append(el("span","Overlapping date exceptions."));}
                dateRanges.push([rule.date,last]);
            }
        }
        const key=rule.date || JSON.stringify([rule.days,rule.week_of_month]);
        if(keys.has(key)){error=true;message.append(el("span","Duplicate exception."));}keys.add(key);
        message.classList.toggle("error",error);valid=valid&&!error;rules.push(rule);
    }
    return {valid,rules};
}
function validateForm() {
    const nameValid=!$("name").validationMessage;
    const hours=collectHours();
    const missingLocation=!$("draft").checked && !$("location").value.trim();
    const missingHours=!$("draft").checked && !hours.rules.some(r=>r.times.length);
    $("location").setCustomValidity(missingLocation?"Location is required for regular destinations.":"");
    $("hours-error").textContent=missingHours?"At least one opening interval is required for regular destinations.":!hours.valid?"Correct the opening-hours errors above.":"";
    const valid=$("default-duration").validity.valid && nameValid && hours.valid && !missingLocation && !missingHours;
    $("save").disabled=busy || !valid;return valid;
}
function newId() {
    if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    return Array.from(bytes, byte => byte.toString(16).padStart(2,"0")).join("");
}
function coordinatesForLocation(coordinates, location) {
    return coordinates?.location === location ? coordinates : null;
}
function drawCoordinates(message) {
    const point = coordinatesForLocation(coordinatePreview, $("location").value.trim());
    $("latitude").value = point?.latitude ?? "";
    $("longitude").value = point?.longitude ?? "";
    $("coordinate-status").textContent = message || (point ? "Resolved via " + point.source : "Not resolved");
    $("matched-address").textContent = point?.matched_address ? "Matched address: " + point.matched_address : point ? "Matched address unavailable" : "";
    const mapNode = $("destination-map");
    if (destinationMarker) { destinationMarker.remove(); destinationMarker = null; }
    mapNode.hidden = !point || typeof L === "undefined";
    $("map-placeholder").hidden = !mapNode.hidden;
    $("map-placeholder").textContent = typeof L === "undefined" ? "Map unavailable" : "Resolve an address to display its location.";
    if (!point) return;
    if (typeof L === "undefined") {
        $("coordinate-status").textContent += " — Map unavailable";
        return;
    }
    if (!destinationMap) {
        destinationMap = L.map(mapNode);
        L.tileLayer(mapSettings.tile_url, {
            attribution: "&copy; OpenStreetMap contributors", maxZoom: mapSettings.max_zoom
        }).addTo(destinationMap);
    }
    const position = [point.latitude, point.longitude];
    destinationMap.invalidateSize();
    destinationMap.setView(position, 16);
    destinationMarker = L.marker(position).addTo(destinationMap);
}
async function resolveAddress() {
    const location = $("location").value.trim();
    if (!location) { drawCoordinates("Enter an address first"); return; }
    await run(async () => {
        drawCoordinates("Resolving address…");
        try {
            const result = await request("/api/destinations/preview-coordinates", "POST", {location});
            if ($("location").value.trim() !== location) return;
            coordinatePreview = result; coordinateEdited = true; dirty = true;
            drawCoordinates();
        } catch (error) {
            drawCoordinates("Resolution failed: " + error.message);
        }
    });
}
function clearEnrichment(message = "Use the entered website to review address and opening-hours suggestions. Nothing is saved until you save the destination.") {
    enrichmentReview = null;
    $("enrichment-review").hidden = true;
    $("enrichment-results").replaceChildren();
    $("enrichment-source").replaceChildren();
    $("enrichment-warnings").replaceChildren();
    $("enrichment-apply").disabled = true;
    $("enrichment-status").textContent = message;
}
function enrichmentSnapshot() {
    const hours = collectHours();
    if (!hours.valid) throw new Error("Correct the opening-hours errors before retrieving website information.");
    const name = $("name").value.trim(), website = $("website").value.trim();
    if (!name) throw new Error("Enter the destination name first.");
    if (!websiteUrl(website)) throw new Error("Enter an absolute HTTP or HTTPS website URL first.");
    return {
        id: editorId,
        body: {name, website, location:$("location").value.trim(),
            opening_hours:hours.rules.filter(rule=>!rule.date && !rule.week_of_month)}
    };
}
function enrichmentLabel(proposal) {
    if (proposal.field === "location") return "Address";
    return "Opening hours — " + normalizeDay(proposal.day);
}
function enrichmentValue(value) {
    return Array.isArray(value) ? (value.join(", ") || "No intervals") : (value || "Not specified");
}
function renderEnrichment(report, snapshot) {
    enrichmentReview = {report, snapshot:JSON.stringify(snapshot), selected:new Set()};
    const source = $("enrichment-source");
    const link = el("a", report.source_url);
    const url = websiteUrl(report.source_url);
    if (url) { link.href=url;link.target="_blank";link.rel="noopener noreferrer"; }
    source.replaceChildren(el("p", "Website entity: " + (report.entity_name || "Not identified")),
        link, el("p", "Retrieved: " + new Date(report.retrieved_at).toLocaleString()));
    $("enrichment-warnings").replaceChildren(...report.warnings.map(message=>el("li",message)));
    $("enrichment-results").replaceChildren();
    const sync = () => { $("enrichment-apply").disabled = !enrichmentReview?.selected.size; };
    for (const [index, proposal] of report.proposals.entries()) {
        const row=el("tr"), acceptance=el("td"), proposed=el("td",enrichmentValue(proposal.proposed));
        acceptance.append(checkbox(false, "Accept " + enrichmentLabel(proposal), checked=>{
            if (checked) enrichmentReview.selected.add(index); else enrichmentReview.selected.delete(index);
            sync();
        }));
        const evidence=el("details");evidence.append(el("summary","Source metadata"),el("pre",proposal.evidence));proposed.append(evidence);
        row.append(acceptance,el("td",enrichmentLabel(proposal)),el("td",enrichmentValue(proposal.current)),proposed);
        $("enrichment-results").append(row);
    }
    $("enrichment-table").hidden = !report.proposals.length;
    $("enrichment-review").hidden = false;
    $("enrichment-status").textContent = report.proposals.length
        ? report.proposals.length + " proposed changes. Review the source, then select the changes to apply."
        : "No supported changes proposed. Check the source and warnings; this does not confirm current information.";
    sync();
}
async function retrieveEnrichment() {
    if (busy) return;
    let snapshot;
    try { snapshot=enrichmentSnapshot(); }
    catch (error) { clearEnrichment(error.message);return; }
    clearEnrichment("Retrieving website information…");
    await run(async()=>{
        try {
            const report=await request("/api/destinations/preview-enrichment","POST",snapshot.body);
            if (JSON.stringify(enrichmentSnapshot()) !== JSON.stringify(snapshot)) {
                clearEnrichment("Destination changed. Retrieve information again.");return;
            }
            renderEnrichment(report,snapshot);
        } catch (error) {
            clearEnrichment("Retrieval failed: " + error.message + ". No destination fields changed.");
        }
    });
}
function applyEnrichment() {
    if (busy || !enrichmentReview?.selected.size) return;
    const {report, snapshot, selected}=enrichmentReview;
    try {
        if (JSON.stringify(enrichmentSnapshot()) !== snapshot) {
            clearEnrichment("Destination changed. Retrieve information again.");return;
        }
        // Prepare and validate the provenance before changing the form.
        const provenance = $("provenance").value.trim() ? JSON.parse($("provenance").value) : {};
        if (!provenance || typeof provenance !== "object" || Array.isArray(provenance)) throw new Error("Provenance must be a JSON object.");
        const previous = provenance.website_enrichment;
        if (previous !== undefined && (!previous || typeof previous !== "object" || Array.isArray(previous))) {
            throw new Error("Existing website_enrichment provenance must be an object.");
        }
        const fields={...previous}, updates=[];
        for (const index of selected) {
            const proposal=report.proposals[index];
            let row=null, key=proposal.field;
            if (proposal.field === "opening_hours") {
                row=[...$("hours").children].find(r=>r.dataset.day===normalizeDay(proposal.day));
                if (!row) throw new Error("Invalid weekday proposal.");
                key += "." + proposal.day;
            } else if (proposal.field !== "location") throw new Error("Unsupported proposed field.");
            fields[key]={source_url:report.source_url,retrieved_at:report.retrieved_at,entity_name:report.entity_name,
                value:proposal.proposed,evidence:proposal.evidence};
            updates.push({proposal,row});
        }
        provenance.website_enrichment=fields;
        const serialized=JSON.stringify(provenance,null,2);
        for (const {proposal,row} of updates) {
            if (row) {
                setSlots(row,proposal.proposed);
                scheduleEdited=true;
            } else {
                $("location").value=proposal.proposed;
                coordinatePreview=null;coordinateEdited=false;
                drawCoordinates();
            }
        }
        $("provenance").value=serialized;
        dirty=true;validateForm();
        clearEnrichment(updates.length + " suggestions applied to the editor. Save to persist; draft status is unchanged.");
    } catch (error) {
        $("enrichment-status").textContent=error.message;
    }
}
function openEditor(record = null) {
    if (busy || !canDiscard()) return;
    fill(record); $("editor-error").textContent = "";
    catalogScroll = window.scrollY; returnRecord = record?.id ?? null;
    $("advanced").open = false;
    $("catalog-view").hidden = true; $("editor-view").hidden = false;
    drawCoordinates();
    validateName();
    window.scrollTo(0,0); $("name").focus({preventScroll:true});
}
function closeEditor() {
    if (busy || !canDiscard()) return;
    showCatalog();
}
function showCatalog() {
    clearEnrichment();
    dirty = false; editing = null; $("editor-error").textContent = "";
    $("editor-view").hidden = true; $("catalog-view").hidden = false;
    requestAnimationFrame(() => {
        if ($("catalog-view").hidden) return;
        const row = [...$("records").children].find(n => n.dataset.recordId === returnRecord);
        (row?.querySelector("button") || $("new")).focus({preventScroll:true});
        window.scrollTo(0,catalogScroll);
    });
}
function fill(record = null) {
    clearEnrichment();
    editing = record ? record.id : null;
    $("editor-title").textContent = record ? "Edit destination: " + record.name : "New destination";
    editorId = record?.id || newId();
    for (const key of ["name","location","website"]) $(key).value = record?.[key] || "";
    $("default-duration").value = record?.default_service_minutes ?? "";
    $("notes").value = destinationNotes(record);
    $("tags").value = (record?.tags || []).join("\n");
    $("provider-ids").value = record?.provider_ids ? JSON.stringify(record.provider_ids,null,2) : "";
    $("provenance").value = record?.provenance ? JSON.stringify(record.provenance,null,2) : "";
    $("draft").checked=!!record?.draft; fillHours(record?.opening_hours || []);
    coordinatePreview = record?.coordinates ?? null; coordinateEdited = false;
    dirty = false; scheduleEdited = false;
}
function nameKey(value) {
    return value.trim().toLowerCase().replace(/ß/g,"ss").replace(/ς/g,"σ");
}
function preview(record, index) {
    const item = el("div"); item.className = "name-match";
    const trigger = button(record.name + " — " + (record.location || "No location"), () => {
        item.classList.toggle("expanded");
        trigger.setAttribute("aria-expanded", String(item.classList.contains("expanded")));
    });
    const details = el("div"); details.className = "match-preview"; details.id = "match-preview-" + index;
    trigger.setAttribute("aria-describedby",details.id);
    trigger.setAttribute("aria-expanded","false");
    details.append(el("strong",record.name),el("p","Location: " + (record.location || "Not specified")),
        el("p","Website: " + (record.website || "Not specified")),el("p","Tags: " + ((record.tags || []).join(", ") || "None")));
    details.append(el("p","Status: "+(record.draft?"Draft":"Regular")),el("p","Notes: "+(destinationNotes(record) || "None")),el("strong","Opening hours"));
    if (!record.opening_hours?.length) details.append(el("p","Not specified"));
    for (const rule of record.opening_hours || []) {
        details.append(el("p",(rule.date ? displayDate(rule.date)+(rule.end_date ? " – "+displayDate(rule.end_date) : "") : (rule.days || []).join(", ")) +
            (rule.week_of_month ? " (week " + rule.week_of_month + ")" : "") + ": " +
            ((rule.times || []).join(", ") || "Closed")));
    }
    item.append(trigger,details); return item;
}
function validateName() {
    const key = nameKey($("name").value);
    const others = records.filter(r => r.id !== editing);
    const exact = key ? others.filter(r => nameKey(r.name) === key) : [];
    const message = !key ? "Name is required." : exact.length ? "A destination with this name already exists." : "";
    $("name-error").textContent = message;
    $("name").setAttribute("aria-invalid",String(!!message));
    $("name").setCustomValidity(message);
    $("save").disabled = busy || !!message;
    const matches = key ? others.filter(r => nameKey(r.name).includes(key) && !exact.includes(r))
        .sort((a,b) => a.name.localeCompare(b.name)) : [];
    const visible = [...exact,...matches].slice(0,8);
    const panel = $("name-matches"); panel.replaceChildren(); panel.hidden = !visible.length;
    if (visible.length) {
        panel.append(el("small","Existing destinations (" + (exact.length + matches.length) + " matches; showing " + visible.length + ")"));
        visible.forEach((record,index) => panel.append(preview(record,index)));
    }
    return validateForm();
}
function recordFromForm() {
    const record = {id:editorId,name:$("name").value.trim(),draft:$("draft").checked};
    for (const key of ["location","website"]) if ($(key).value.trim()) record[key] = $(key).value.trim();
    if ($("default-duration").value !== "") record.default_service_minutes = $("default-duration").valueAsNumber;
    record.notes = $("notes").value.trim();
    const tags = $("tags").value.split("\n").map(t => t.trim()).filter(Boolean); if (tags.length) record.tags = tags;
    for (const [id,key] of [["provider-ids","provider_ids"],["provenance","provenance"]]) if ($(id).value.trim()) {
        const value = JSON.parse($(id).value); if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error(key + " must be a JSON object"); record[key] = value;
    }
    const original = records.find(r => r.id === editing);
    if (!original || Object.hasOwn(original, "opening_hours") || scheduleEdited) {
        record.opening_hours = collectHours().rules;
    }
    if (!tags.length && original?.tags?.length === 0) record.tags = [];
    if (coordinateEdited && coordinatesForLocation(coordinatePreview, record.location)) record.coordinates = coordinatePreview;
    return record;
}
function remove(record) {
    if (!confirm("Delete " + record.name + "? Plans referencing this destination may stop working.")) return;
    if (editing === record.id && !canDiscard()) return;
    run(async () => {await request("/api/destinations/"+encodeURIComponent(record.id),"DELETE"); notice("Deleted " + record.name); await refresh();});
}
let mapSettings = {tile_url:"/tiles/{z}/{x}/{y}.png",max_zoom:19};
function initialize() {
    request("/api/map-config").then(settings => {mapSettings = settings;}).catch(error => console.error("Map configuration unavailable", error));
    const required = ["notice","search","new","reload","close","cancel","catalog-view","editor-view","advanced","editor","add-recurring","add-date","recurring","dates","draft","notes","status-filter","hours-error","records","count","name-error","name-matches","save","editor-error","editor-title","name","location","website","tags","provider-ids","provenance","hours","latitude","longitude","resolve","coordinate-status","matched-address","destination-map","map-placeholder","enrichment-panel","enrichment-retrieve","enrichment-status","enrichment-review","enrichment-source","enrichment-warnings","enrichment-table","enrichment-results","enrichment-apply","enrichment-dismiss"];
    const missing = required.filter(id => !$(id));
    if (missing.length) throw new Error("Missing page elements: " + missing.join(", ") + ". Reload the page to update its assets.");
    $("search").addEventListener("input",drawRecords); $("status-filter").addEventListener("change",drawRecords);
    $("new").addEventListener("click",()=>openEditor());
    $("reload").addEventListener("click",()=>run(async()=>{await refresh();notice("Catalog loaded.");}));
    for(const id of ["close","cancel"]) $(id).addEventListener("click",closeEditor);
    document.addEventListener("keydown",event=>{if(event.key === "Escape" && !$("editor-view").hidden){event.preventDefault();closeEditor();}});
    $("name").addEventListener("input",validateName);
    $("resolve").addEventListener("click",resolveAddress);
    $("enrichment-retrieve").addEventListener("click",retrieveEnrichment);
    $("enrichment-apply").addEventListener("click",applyEnrichment);
    $("enrichment-dismiss").addEventListener("click",()=>clearEnrichment("Review dismissed. No destination fields changed."));
    $("location").addEventListener("input",()=>{
        if (!coordinatesForLocation(coordinatePreview, $("location").value.trim())) {
            coordinatePreview = null; coordinateEdited = false; drawCoordinates();
        }
    });
    $("editor").addEventListener("input",event=>{if(event.target.closest("#enrichment-panel"))return;dirty=true;if(event.target.closest(".slots, .exception-day, .exception-week, .exception-date")) scheduleEdited=true;validateForm();});
    $("editor").addEventListener("change",event=>{if(event.target.closest("#enrichment-panel"))return;dirty=true;if(event.target.closest(".slots, .exception-day, .exception-week, .exception-date")) scheduleEdited=true;validateForm();});
    for(const [id,kind,target] of [["add-recurring","recurring","recurring"],["add-date","date","dates"]]) $(id).addEventListener("click",()=>{$(target).append(scheduleRow(kind));dirty=true;scheduleEdited=true;validateForm();});
    $("editor").addEventListener("submit",event=>{event.preventDefault();if (!validateName()) return;run(async()=>{
        $("editor-error").textContent = "";
        const record=recordFromForm();
        const matches = await request("/api/destinations/duplicate-check","POST",record);
        if(matches.length && !confirm("Possible duplicate destinations:\n"+matches.map(m=>m.name+" — "+(m.location||"No location")+" ("+m.reasons.join(", ")+")").join("\n")+"\nSave anyway?")) return;
        const saved = await request(editing?"/api/destinations/"+encodeURIComponent(editing):"/api/destinations",editing?"PUT":"POST",record);
        returnRecord = record.id; showCatalog(); notice("Saved "+record.name+(saved.location && !saved.coordinates ? " — coordinates unresolved; use Resolve to retry." : "")); await refresh();
    });});
    window.addEventListener("beforeunload",event=>{if(dirty){event.preventDefault();event.returnValue="";}});
    run(async()=>{await refresh();notice("Catalog loaded.");});
}
try {
    initializeExchange();
    initialize();
} catch (error) {
    console.error("Destination catalog initialization failed", error);
    const status = $("notice");
    if (status) {
        status.textContent = "Catalog initialization failed: " + error.message;
        status.classList.add("error");
    }
}

function initializeExchange() {
    const copyIcon='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>';
    for(const button of document.querySelectorAll("[data-copy-resource]")){
        const label=button.getAttribute("aria-label");
        button.innerHTML=copyIcon;button.title=label;
        let timer;
        button.onclick=async()=>{
            try{
                const response=await fetch("/api/import/resources/"+button.dataset.copyResource);
                if(!response.ok)throw Error("Could not load format resource");
                const content=await response.text();
                let copied=false;
                if(navigator.clipboard && window.isSecureContext){try{await navigator.clipboard.writeText(content);copied=true;}catch(error){/* Try legacy clipboard fallback. */}}
                if(!copied) {
                    const input=el("textarea");input.value=content;input.style.position="fixed";input.style.opacity="0";document.body.append(input);input.select();
                    try{if(!document.execCommand("copy"))throw Error("Clipboard unavailable");}finally{input.remove();button.focus();}
                }
                clearTimeout(timer);button.textContent="✓";button.title="Copied!";
                timer=setTimeout(()=>{button.innerHTML=copyIcon;button.title=label;},2000);
            }catch(error){$("exchange-status").textContent=error.message;}
        };
    }
    let candidates=[], selected=new Set();
    const status=message=>{$("exchange-status").textContent=message;};
    const render=()=>{
        $("import-results").replaceChildren();
        for(const candidate of candidates){
            const row=el("article");
            const record=candidate.record;
            const label=el("label");
            const check=checkbox(selected.has(candidate.index),"Select row "+(candidate.index+1),checked=>{if(checked)selected.add(candidate.index);else selected.delete(candidate.index);sync();});
            check.disabled=exchangeBusy||candidate.status!=="new";
            label.append(check,el("strong"," "+(record?.name||"Row "+(candidate.index+1))+" — "+candidate.status));
            row.append(label,el("p",record?.location||""),el("p",candidate.message||""));
            if(record){const details=el("details");details.append(el("summary","Record details"),el("pre",JSON.stringify(record,null,2)));row.append(details);}
            $("import-results").append(row);
        }
        sync();
    };
    const sync=()=>{$("import-commit").disabled=exchangeBusy||!selected.size;$("import-select").disabled=exchangeBusy||!candidates.some(c=>c.status==="new");$("import-clear").disabled=exchangeBusy||!selected.size;};
    let exchangeBusy=false;
    const execute=async action=>{
        if(exchangeBusy||busy)return;
        exchangeBusy=true;
        const controls=[...$("exchange-view").querySelectorAll("button,input,select")];
        const enabled=controls.filter(c=>!c.disabled);enabled.forEach(c=>c.disabled=true);
        try{await action();}catch(error){status(error.message);}finally{enabled.forEach(c=>c.disabled=false);exchangeBusy=false;render();}
    };
    const reset=()=>{candidates=[];selected.clear();status("");render();};
    $("exchange-open").onclick=()=>{if(busy)return;sync();$("catalog-view").hidden=true;$("exchange-view").hidden=false;window.scrollTo(0,0);$("exchange-close").focus();};
    $("exchange-close").onclick=()=>{if(exchangeBusy)return;$("exchange-view").hidden=true;$("catalog-view").hidden=false;$("exchange-open").focus();};
    $("import-file").onchange=reset;
    $("import-review").onclick=()=>execute(async()=>{
        reset();
        const file=$("import-file").files[0];if(!file)throw Error("Choose a file first.");
        if(file.size>2000000)throw Error("Import exceeds 2 MB.");
        candidates=await request("/api/import/review","POST",{format:"yaml",content:await file.text()});
        status(candidates.length+" candidates reviewed. Select new records to import.");
    });
    $("import-select").onclick=()=>{selected=new Set(candidates.filter(c=>c.status==="new").map(c=>c.index));render();};
    $("import-clear").onclick=()=>{selected.clear();render();};
    $("import-commit").onclick=()=>execute(async()=>{
        if(!selected.size)return;
        const results=await request("/api/import/commit","POST",{candidates:candidates.filter(c=>selected.has(c.index)),selected_indices:[...selected]});
        const byIndex=new Map(results.map(c=>[c.index,c]));
        candidates=candidates.map(c=>byIndex.get(c.index)||c);selected.clear();
        status(results.filter(c=>c.status==="added").length+" imported; "+results.filter(c=>c.status!=="added").length+" rejected.");
        try { await refresh(); } catch(error) { status($("exchange-status").textContent + " Catalog refresh failed: " + error.message); }
    });
    $("export-download").onclick=()=>execute(async()=>{
        const format="yaml";
        const content=await request("/api/export","POST",{format,ids:$("export-scope").value==="filtered"?filtered().map(r=>r.id):null});
        const url=URL.createObjectURL(new Blob([content],{type:"application/yaml"}));
        const link=el("a");link.href=url;link.download="tourguide-destinations."+format;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
        status("Export downloaded.");
    });
    render();
}
