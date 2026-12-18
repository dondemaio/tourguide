# Tourguide roadmap

This living document describes delivery order and product milestones. See [ARCHITECTURE.md](ARCHITECTURE.md) for requirements and design principles. Future PR numbers and version labels are provisional, not release commitments.

## Delivery priorities

Move through the foundational work quickly, without overengineering. The Web UI is the primary product interface; the REST API supports automation. The transitional CLI has been retired; the Web UI and REST API are the supported interfaces.

Reliable solver behavior, reusable destinations, structured results and callable application logic are the essential prerequisites for the initial route-planning UI. Import/export must be available by the usable Web milestone, but need not block the first route-map UI. If caching, optional visits or date-range optimization delay it materially, defer those features. Map-based planning is the next feature priority, followed by completing Web import/export and then destination discovery.

## Near-term PR sequence

| PR | Scope |
|---|---|
| #1 | Switzerland OSM download script (merged; download tested by user) |
| #2 | Architecture and roadmap |
| #3 | Test infrastructure and baseline tests |
| #4 | Solver correctness, mandatory visits, disjunctions, unreachable legs and error handling |
| #5 | Opening-hours processing, validation, clipping and exceptions |
| #6 | Reusable destination repository, route references, lossless YAML exchange and simple CSV candidate collection |
| #7 | Structured route results, destination identities, schedule and travel metrics |
| #8 | Geocoding and travel cost caching |
| #9 | Optional destinations and visit priorities |
| QA (before #11) | Consolidation, consistency, validation and regression coverage |
| Deferred #10 | Date-range optimization (best single day), including UI; retained for later delivery after the usable Web application |
| #11 | Complete initial application service layer and REST API for planning and destination management; extract shared logic throughout earlier PRs; use the directory mount established during QA |
| #12 | Initial Web UI: calculate a route from existing inputs, display itinerary and interactive map with named markers |
| #13 | Destination management UI (merged) |
| #14 | SQLite persistence and migrations (merged) |
| #15 | Interactive route definition, saved plans and CLI retirement (merged) |
| #16 | Destination management improvements, date-range exceptions and flexible date entry (merged) |
| #17 | Roadmap updates |
| #18 | Persistent address-bound destination coordinates, on-demand resolution and synchronous maintenance API (merged) |
| #19 (proposed) | Destination coordinate management and graphical address verification |
| #20 (proposed) | Saved destination markers on planning map and individual selection |
| #21 (merged) | Freehand polygon selection and candidate management |
| Deferred | Geographic buffer and nearby destination suggestions (optional future enhancement) |
| #22 (merged) | Destination import/export Web UI, shared duplicate checks and import review; persistent candidate inbox deferred |
| #23 (merged) | Local Overpass destination discovery, geographic discovery UI and shared import workflow |
| #24 (merged) | Local-first infrastructure, automatically provisioned persistent services and offline operation |
| #25 (proposed) | Explicit review-only website enrichment from structured metadata: address and per-weekday opening hours, source evidence, selective application to the destination editor |
| Later | Website verification and broader enrichment, advanced planning, additional providers and collaboration |

## Product milestones

| Milestone | Completion criteria |
|---|---|
| v0.1 — Application foundation | Validated inputs, reusable destinations, tested solver constraints and structured results; import/export services targeted here but may finish before v0.2. |
| v0.2 — Usable Web application | Manage, import and export destinations; define trips; calculate and inspect routes on a map and in an itinerary. Docker deployment and REST API available. CLI retired. |
| v0.3 — Destination discovery | Search by term and geographic area, review available candidate metadata and coverage limitations, deduplicate and import selected records. |
| v0.4 — Enrichment and verification | Retrieve missing information and detect changes from destination websites; review source-backed proposals before applying them. |
| v0.5 — Advanced planning | Implement deferred date-range optimization (best single day within a user-specified range), including comparison of all omission penalties; distribute visits across independent day trips, then support continuous multi-day trips with overnight stays. |

The first Web deployment may be single-user in a trusted environment. Shared access requires appropriate security and safe persistence before it is enabled; this is a deployment gate, not a reason to postpone the initial UI. Full collaborative features have no fixed milestone yet.

If any near-term feature is deferred to accelerate the Web UI, keep it explicitly on the roadmap and reschedule it rather than silently dropping it. Shared deployment safeguards must be implemented before collaborative access, regardless of PR numbering.

Date-range optimization is explicitly retained, but postponed because group tours usually have limited date flexibility. Resume after the usable Web application, with exact order relative to discovery to be agreed. Future PR numbers remain provisional.

## Destination coordinate management

PR #18 established optional persistent coordinates coupled to the exact saved location, invalidation on address changes, on-demand resolution and reuse during planning, and synchronous maintenance modes missing, refresh and all. No startup geocoding. Maintenance reports identify failed destinations by ID, name and location. Provider-specific persistence policies are deferred until a commercial provider is considered; review its terms before integration.

Next increment:
- Show copyable read-only coordinates and resolution status/source in the destination editor.
- Resolve the currently entered unsaved address explicitly, without modifying the catalog.
- Automatically resolve new or changed addresses on save through the application service; retain unchanged coordinates and reuse a successful explicit resolution rather than making a duplicate request.
- Display the provider's matched address and a small interactive map centered on the resolved point. A match is not proof of correctness; clear stale previews when the address changes.
- Allow saving unresolved destinations after provider failure, with visible feedback and retry support. Cancel discards unsaved changes.
- Test save and preview lifecycles, stale results, failures and map behavior in a real browser.

Manual coordinate correction (including draggable markers) is a later enhancement; preserve manual corrections unless explicitly replaced.

## Map-based destination selection and graphical planning

Select candidates from the saved destination catalog, independently of external destination discovery. The map becomes an active planning surface, not just a route-result visualization.

Initial delivery:
- Reuse persisted destination coordinates and existing map integration. Report unresolved locations and exclude drafts from route candidates. Do not automatically bulk-geocode on map load.
- Display saved destinations on the planning map before route calculation.
- Provide an explicit freehand selection mode: press, drag an outline and release to close the polygon automatically. Preserve ordinary map navigation outside selection mode. Handle invalid or self-intersecting outlines explicitly.
- Identify destinations inside or on the polygon boundary. Optionally, in a future increment, offer a configurable geographic buffer outside the polygon, with nearby candidates distinguished from primary candidates. Geographic proximity is not a driving-time estimate.
- Provide a selected-only list and synchronized map markers, individual and bulk selection, map filtering, date-specific opening hours and default visit durations. Improve the manual destination picker separately. Nearby suggestions are not automatically added.
- Transfer explicitly selected candidates into the route editor, preserving existing visits and avoiding accidental duplicates. Support the existing mandatory/optional and priority controls; geographic selection does not change solver constraints.
- Review map/editor/candidate-panel layout together with this feature. Test geometry, candidate classification, selection and route transfer, and verify drawing and navigation in a real browser.

Deliver in focused increments if needed: saved destination markers and individual selection; freehand selection and candidate transfer. Geographic buffer and nearby suggestions are deferred based on experience with lasso selection. No routing-provider matrix calls are needed for geographic selection itself. Keep geometry and UI logic independently testable.

Later extensions: multiple areas, additive/subtractive selection, editable polygons, saved regions, open-line corridor selection, and routing-aware detour suggestions. These are not initial delivery requirements.

## Discovery ingestion design

Use a provider-independent normalized candidate review workflow shared with file imports. The initial backend uses local Overpass viewport and drawn polygon searches, an explicit search button, category aliases and separate discovery markers. Search results retain provider identity, raw hours and provenance, and selected results use the shared duplicate-aware import workflow without overwriting catalog records. Missing or unverified hours remain drafts until explicitly reviewed and accepted. User testing found insufficient shop coverage and stale business metadata for real-world shop discovery, despite satisfactory address and street lookup. Keep the local provider as an optional source of candidates; use external discovery tools and the manual/YAML catalog workflows when coverage is inadequate. Before investing in additional providers, assess coverage, recency, accuracy and offline/privacy trade-offs against representative known businesses. Future enrichment and configurable category mappings remain optional.

## Website enrichment

Start with an explicit per-destination request against the supplied website.
The initial increment extracts supported JSON-LD business address/weekly
opening hours, presents only differences, and retains source URL, retrieval
timestamp and accepted field evidence. Review changes before saving and preserve
all existing exception schedules and draft status. No background requests,
automatic catalog overwrites, mandatory cloud APIs, or hosted AI extraction.
Validate and pin public network addresses, respect basic robots policies, bound
retrieval and distrust the returned content.

Evaluate this increment against representative known shop websites before
investing in linked-page retrieval, complex HTML/PDF extraction, periodic
verification or AI-assisted extraction. Lack of usable metadata and website
access failures are normal outcomes, not evidence of closure or always-open
business hours.

## Future scheduling preferences

The initial single-day planner uses a fixed departure and a hard latest arrival deadline. Future advanced planning (v0.5) should separate hard constraints from optimization preferences:

- Fixed departure: leave at the specified time.
- Earliest completion: minimize the end arrival time.
- Latest departure: maximize departure time while meeting the deadline.
- Shortest journey: minimize elapsed time including waiting.
- Minimum driving: minimize travel time.
- Minimum waiting: minimize idle time.

Flexible departure requires an explicit earliest permitted departure. Define objective precedence, optional-visit penalties, tie-breaking and trade-offs before implementing these strategies. Preferences must never relax hard constraints. Compare schedules and visit orders with deterministic regression cases. Exact delivery order relative to date-range planning remains open.

## Additional backlog

Items below extend the near-term scope; their order is not yet agreed.

- Low priority: overnight opening hours and flexible visit durations: preferred and minimum duration, shortening penalties and configurable trade-offs with travel and waiting time.
- Rendering: preserve destination names in Google Maps links using provider place IDs where available or name/address matching; preserve named features in exports.
- Planning: fixed appointments, alternative destinations, precedence, travel/distance/waiting limits, configurable objectives and route comparison.
- Destination collection: downloadable simple spreadsheet template, direct XLSX imports, shared Excel/Google Sheets workflows, map URL submissions, pasted unstructured chats/emails, and JSON programmatic exchange.
- Candidate inbox: persist incomplete and unverified submissions separately, track source/contributor, normalize and enrich before approval, preserve raw information and review state; common workflow for discovery and manual submissions.
- Collaboration: mobile-friendly contribution form, invitation-based shared collections, restricted contributor access and review ownership; security and transactional persistence before shared deployment.
- Discovery: additional providers, administrative-region searches, optional local OSM indexing.
- Opening-hours normalization: source-independent deterministic parsing of common free-text expressions, optional multilingual AI-assisted extraction, manual editor and review; preserve original text and never use unverified hours for planning.
- Enrichment: complex documents, optional LLM extraction, periodic verification and change reports.
- Visualization: standalone HTML maps, GeoJSON, GPX and printable itineraries.
- Collaboration: personal/shared plans, contributor identity, access control, change history and concurrent editing; evaluate transactional persistence as needed.
- Quality and operations: expanded integration and UI tests, reproducibility, backup/recovery and deployment documentation. Basic tests and deployment instructions accompany the corresponding near-term features.

## Development process

Discuss scope, inspect current implementation, implement on a dedicated branch, test and open a PR targeting `develop`. Review before merging. No backwards compatibility or migration layers are required during personal-project development; update schemas and examples directly. Keep PRs focused, record limitations and decisions, and update this roadmap as milestones and priorities change. After the first Web product, prefer vertical feature delivery across application services, API and UI rather than long backend-only phases.

## Large-catalog performance and scalability (future PR)

Benchmark synthetic catalogs of 1,000, 10,000 and 50,000 destinations, including dense clusters and dispersed locations. Measure startup, filtering latency, lasso classification, marker updates, selection rendering and browser memory on representative hardware. Establish baseline and responsiveness targets before optimizing. Evaluate debounced search, bulk marker operations, cached date eligibility, incremental or virtualized selection rows, spatial indexing and server-side filtering only where measurements justify them. Preserve selection semantics, filter correctness and offline/local deployment; add regression benchmarks and document results. Schedule before large-scale discovery/import workflows if catalog growth warrants it.
