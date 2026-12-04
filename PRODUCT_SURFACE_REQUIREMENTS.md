# CurioShelf product surface requirements

Industry-backed requirements for the CurioShelf web/product UI. Derived from
[reports/CMS UI best practices.md](../reports/CMS UI best practices.md) and notes under
`research_notes/CMS UI best practices/` (headless CMS, DAM, production trackers,
video/copy CMS, game/interactive CMS, UX IA).

**Product stance:** CurioShelf is a **graph-first production CMS**. Universe =
workspace. Entities, edges, media (CAS), and runs are the core. **Editorial**
(video + copy) and **Interactive** (game/dialogue/quest) are **peer pillars**,
not Media afterthoughts. Shared identity and navigation unify pillars; editors
stay type-specific.

Related design: [development/design-cms-versioned-core.md](../development/design-cms-versioned-core.md),
web UI under `curioshelf/web/`.

---

## 1. Information architecture (shell)

### Must-have

| ID | Requirement |
|----|-------------|
| IA-1 | Persistent admin shell: top bar + left module rail + main workspace + optional context rail |
| IA-2 | **Universe switcher** as first-class top control (not buried in settings) |
| IA-3 | Global search across entities, media, runs, and (later) transcripts/copy |
| IA-4 | Left rail modules as peers: **Entities · Edges · Media · Runs · Editorial · Interactive · Workflows · Settings** |
| IA-5 | Breadcrumbs for list → detail → related traversal |
| IA-6 | User/principal visible; destructive and promote actions confirm |

### Should-have

| ID | Requirement |
|----|-------------|
| IA-7 | Saved **Working Views** (filters/sorts) scoped by universe + draft/canonical |
| IA-8 | Command palette / keyboard accelerators for power users |
| IA-9 | Activity timeline filterable by comments, status, publishes |

### Mapping

| Industry | CurioShelf |
|----------|------------|
| Space / Project / Title | Universe |
| Content Manager | Entities (+ kind filter) |
| Media Library / DAM | Media (CAS) |
| Jobs / Builds | Runs |
| Video + editorial apps | Editorial module |
| Narrative / live-ops / data assets | Interactive module |

---

## 2. Shared object loop (all pillars)

### Must-have

| ID | Requirement |
|----|-------------|
| OBJ-1 | List / board / grid with human title, kind chip, status chip, updated time |
| OBJ-2 | Detail is a **task surface**: identity header + progressive sections/tabs — never default JSON dumps |
| OBJ-3 | Detail tabs: **Attributes · Edges (in/out) · Media · Runs · Draft/Canonical · Preview/Simulate** (show only what applies) |
| OBJ-4 | Typed **incoming / outgoing** edge panels with counts; neighbors are traversable |
| OBJ-5 | Edge create via **picker/search**, not raw ID paste |
| OBJ-6 | Explicit **draft → canonical** promote; status chips orthogonal to review stage |
| OBJ-7 | History list + restore entry point |
| OBJ-8 | Permissions-aware empty chrome (hide/disable unauthorized actions) |
| OBJ-9 | Empty and error states that explain next action |

### Should-have

| ID | Requirement |
|----|-------------|
| OBJ-10 | Multi-pane open of related records (keep parent context) |
| OBJ-11 | Bulk actions: promote, discard, attach edges, enqueue runs |
| OBJ-12 | Smart collections / facet counts (e.g. missing views, unapproved locks) |

### Anti-patterns (disallowed)

- Dumping raw CMS/API JSON as the primary detail view
- One undifferentiated “comment” UX for video timecodes and copy field anchors
- Treating Editorial or Interactive as a sub-tab under Media only
- Promote that silently rewrites history without an immutable tip / badge model

---

## 3. Editorial pillar — video + copy

Editorial is a **peer module**. Video and copy share Media/Entity identity but use
**different detail panes**.

### 3.1 Video

#### Must-have

| ID | Requirement |
|----|-------------|
| VID-1 | Video detail: primary **player** with scrub + duration |
| VID-2 | **Version stack** on the same media identity (newest tip; prefer replace-source over delete+reupload) |
| VID-3 | Processing / ingest status visible on detail and list |
| VID-4 | Metadata panel (title, description, tags, rights-ish fields as attributes) |
| VID-5 | Attach video media from entity context; reverse “used by” on media |

#### Should-have

| ID | Requirement |
|----|-------------|
| VID-6 | Timecode- and range-anchored **review comments** with threads |
| VID-7 | Share / review links (expiry, permission) separate from delivery publish |
| VID-8 | Side-by-side or A/B **version compare** |
| VID-9 | Track children: captions/subtitles, transcripts (seekable), chapters — draft/publish per track + locale |
| VID-10 | Non-destructive clip ranges and/or immutable derived clip digests |

#### Later

| ID | Requirement |
|----|-------------|
| VID-11 | Publish **destinations** matrix (embed / social / partner) vs review distribute |
| VID-12 | NLE / panel-ID sync for comic previs (Frame.io ↔ Premiere analogue) |
| VID-13 | AI-assisted caption/chapter generation pipelines |

### 3.2 Copy / editorial text

#### Must-have

| ID | Requirement |
|----|-------------|
| CPY-1 | Schema-driven **structured fields** (not only freeform docs) |
| CPY-2 | Portable / block rich text for long-form where needed |
| CPY-3 | References to entities/media via pickers (edges or typed refs) |
| CPY-4 | Draft / publish (or draft / canonical) with clear badge |
| CPY-5 | Field-level history entry points where versioning exists |

#### Should-have

| ID | Requirement |
|----|-------------|
| CPY-6 | Perspective-aware **preview** (draft vs canonical) |
| CPY-7 | Field/block-anchored review comments (distinct from video timecode comments) |
| CPY-8 | Side-by-side or structured **diff** between revisions |

#### Later

| ID | Requirement |
|----|-------------|
| CPY-9 | Multi-entity **Content Releases** / coordinated go-live bundles |
| CPY-10 | Locale variants as first-class keyed content |

---

## 4. Interactive pillar — games & interactive narrative

Interactive is a **peer module** for content that drives play: characters, items,
places, dialogue, quests, choices, live-ops tables — still on the same graph.

### Must-have

| ID | Requirement |
|----|-------------|
| INT-1 | Kind-filtered **object library** (character, setting, prop, quest, dialogue, item, …) |
| INT-2 | Clear split in UX between **data objects** and **composition/delivery units** (scenes, bundles, runs) |
| INT-3 | Quest/dialogue modeled as entities + **typed edges** (`contains`, `requires`, `unlocks`, `speaks`, choice edges with conditions) — not opaque JSON blobs in the primary UI |
| INT-4 | Sticky **inspector** while browsing library or graph |
| INT-5 | **Simulate / Play** pane: walk choice edges, show live variables / state |
| INT-6 | Validation surfacing: broken edges, missing media, duplicate IDs |
| INT-7 | Export/checkout as runtime handoff remains a first-class action (already CMS ops) |

### Should-have

| ID | Requirement |
|----|-------------|
| INT-8 | Dual authoring: **flow canvas** and/or **prose-with-markup** (Articy / Ink patterns) |
| INT-9 | Casting / breakdown UI (entity ↔ scene membership with counts) |
| INT-10 | Immutable **release / badge** channels for staging → prod (CCD-like promote) |
| INT-11 | Localization table browse (keyed strings/assets) |
| INT-12 | Balance / catalog tables as list+detail |

### Later

| ID | Requirement |
|----|-------------|
| INT-13 | Live-ops overrides as **env-scoped attribute layers** (not silent canonical edits) |
| INT-14 | Deep graph canvas with saved perspectives (Bloom-like) |
| INT-15 | Invite-gated playtest links bound to a run |

### Mapping

| Industry | CurioShelf |
|----------|------------|
| DataAsset / Articy Entity / catalog item | Entity kind |
| AssetReference / casting / divert | Edge |
| CCD entry / external resource | Media (CAS) |
| Content build / playtest / promote | Run (+ staging/promote) |
| Flow / knot / passage / quest | Interactive entities + choice edges |
| Simulation / PIE / play-as-you-write | Simulate pane / run player |

---

## 5. Media / DAM (shared under Media module)

### Must-have

| ID | Requirement |
|----|-------------|
| MED-1 | Browse grid + search + filter rail + preview |
| MED-2 | Asset detail: preview, metadata, versions/derivatives, related, usage |
| MED-3 | Upload / ingest with clear progress and failure states |
| MED-4 | Collections or packages as curated sets (distinct from filesystem path) |

### Should-have

| ID | Requirement |
|----|-------------|
| MED-5 | Facets / smart collections (e.g. missing required views) |
| MED-6 | Bulk attach / retag / enqueue processing |
| MED-7 | Rights / license fields when present on records |

---

## 6. Runs & workflows

### Must-have

| ID | Requirement |
|----|-------------|
| RUN-1 | Runs listed with status, kind, timestamps; open isolate / attach to universe |
| RUN-2 | Run detail: producing/consuming links to entities/media; log summary (not raw log dump as only UI) |
| RUN-3 | Same status grammar vocabulary as content where possible |
| WF-1 | Workflows entry for ops that change draft/canonical, review, or promote |

### Should-have

| ID | Requirement |
|----|-------------|
| RUN-4 | Diff run output vs universe tip |
| WF-2 | ReviewSession objects distinct from PublishState |

---

## 7. Phased delivery (product cut)

### Phase A — object loop (current web UI foundation)

Ship excellent Entities list→detail, edge walk, universe/run open, Media browse
basics, draft/canonical visibility, no JSON-as-UI. Aligns with work already
started in `curioshelf/web/`.

**Acceptance stories:** `STU-01`…`STU-21` in
[`production/foundations/user-stories.md`](../production/foundations/user-stories.md).
**Action layer:** `curioshelf.web.studio.StudioDesk` / `StudioHarness` (and
`POST /api/v1/studio/do`) plus `CmsHarness` for CMS ops and
`curioshelf.tools` for product tools (`sprites.*`, `folk.*` asset one-offs) —
FOLK pipelines call `folk.asset_ops` / `curioshelf.tools.execute`. Coverage:
`pytest tests/test_studio_acceptance.py --cov=curioshelf`.

### Phase B — Editorial + Interactive peers

- Left rail: add **Editorial** and **Interactive** modules
- Video: player + version stack + metadata (VID-1…5)
- Copy: structured attribute forms + refs (CPY-1…5)
- Interactive: kind library + simulate walking edges (INT-1…7)

### Phase C — review, tracks, releases

Timecode/field review, captions/transcripts/chapters, version compare, casting,
release badges, smart collections, bulk ops.

### Phase D — depth

Content Releases, live-ops layers, destinations matrix, deep graph canvas,
NLE/previs comment sync, AI assist.

---

## 8. Open product decisions

These change widgets, not the shell or concept map:

1. Interactive authoring modality: canvas, prose-markup, or both in v1?
2. Video review depth in Phase B: player+versions only, or timecode comments too?
3. Live-ops: env-scoped layers only, or editable overrides on canonical attributes?

---

## 9. Sources

Full narrative synthesis and citations:
[`reports/CMS UI best practices.md`](../reports/CMS UI best practices.md)

Research notes:
`research_notes/CMS UI best practices/`
(`headless_content_cms.md`, `dam_media_cms.md`, `production_graph_uis.md`,
`ux_ia_best_practices.md`, `video_and_copy_cms.md`, `game_interactive_cms.md`).
