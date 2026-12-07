# Game asset pipeline — user stories

Status: normative acceptance catalog for the **game-asset host component** —
hosting **Pale Blue Dot**, **Boulder Roll**, and **FOLK** generation behind one
CurioShelf production surface.

This is **one family of production components** on the same continuum as film,
streaming, and editorial — not a separate “game CMS,” and not a child of Media.
Films already ship interactive scene components (DVD/Blu-ray menus); platforms
already publish **linear media, interactive titles, and games in one catalog**
(e.g. Netflix); games already ship timed cinematics. Media assets and game
assets are **peers on the same graph**; primary goal picks the pane (VID player vs
scene-menu/simulate vs contact sheet vs listening), not a parent/child hierarchy
or siloed product mode.

Tracking issue: [#12](https://github.com/rl337/curioshelf/issues/12).  
Sibling requirements: [PRODUCT_SURFACE_REQUIREMENTS.md](PRODUCT_SURFACE_REQUIREMENTS.md).  
Peer story catalogs: FOLK/Studio in `production/foundations/user-stories.md`
(previs, locks, editorial-timed work remain peers — do not collapse them into GA-*).

Tests and STU cases SHOULD cite story IDs below. Issue checklists (#1–#14) stay the
engineering contract; these stories are the product acceptance view of the same gaps.

**HI/UX binding:** every Studio-facing story must also satisfy
[PRODUCT_SURFACE_REQUIREMENTS.md](PRODUCT_SURFACE_REQUIREMENTS.md) (IA / OBJ / Editorial /
Interactive / MED / RUN) and `reports/CMS UI best practices.md`. Pipeline APIs without a
graph-first task surface are incomplete acceptance.

**Story shape:** MechaHarness-aligned — **Narrative** (human walk), **Implementation** (design details), **QA** (verification / MechaHarness *validation*). See § Story shape below.

---

## HI / UX principles (production coexistence)

Plan and accept work against these, not as a later polish pass:

1. **One continuum; Media ↔ game assets are peers.** Match-3 cells, cutscenes,
   animation, scene menus, interactive episodes, quests, loc, and stems share the
   universe shell (IA-1…6, OBJ-1…9). Streaming catalogs that mix titles and games
   (and DVD scene indexes before them) are the proof: film ↔ interactive ↔ game is
   emphasis, not ontology. **Media is not the parent of game assets.** Interactive /
   Editorial / Media are lenses; none walls off the others. No FOLK-only drawer; no
   game-under-Media or media-under-game IA.
2. **Object loop before widgets.** Kind-filtered library → sticky inspector → progressive tabs
   (Attributes · Edges · Media · Runs · Draft/Canonical · Preview). **No primary JSON dumps**
   (OBJ-2; INT-1…4). Kinds from every component family appear in the same browse grammar.
3. **Data vs delivery.** Catalog entities (pieces, props, recipes, strings) stay distinct from
   composition/export units (packs, releases, cutscene delivers, runs) (INT-2, INT-7, INT-10).
4. **Status ≠ review.** Ladder chips (placeholder→…→final) are orthogonal to review stage /
   candidate selection (OBJ-6). Promote is explicit; immutable release/badge for packs (INT-10).
5. **Type-specific review panes (by goal, not silo).** Image candidates → contact sheet
   (DAM). Cutscene/anim → player + timecode (VID). Audio → listening + stems (not vision).
   Loc → source\|target table (INT-11). Never one comment UX for all kinds.
6. **Preview is the proof.** Game-size raster, turntable, waveform, scrubbed cutscene,
   pseudo-locale — never “open the JSON” as preview (MED-1…2; VID-1; INT-5 analogue).
7. **Validation in the chrome.** Missing required states, contract breaches, stale pins, broken
   deps show as actionable empty/error states with next step (OBJ-9, INT-6, MED-5).
8. **Keyboard + permissions.** Review approve/reject/next are keyboard-first (IA-8); unauthorized
   actions hidden/disabled (OBJ-8).
9. **Headless parity.** Every Studio verb has CLI/client/`backend=mock` twin — HI does not block CI.

| Product surface ID | Implication for this component family |
|--------------------|----------------------------------------|
| IA-4 | Peer lenses; game kinds at **same level** as cutscene/anim/media kinds |
| INT-1 + OBJ | Kind library for `match3-piece`, recipes, strings, stems **beside** media/story peers — not nested under Media |
| OBJ-1…3, MED-1…2 | Completeness grid + media preview, not raw cells |
| OBJ-6, INT-10, WF-1 | Draft/canonical + release badge ≠ judge pass |
| OBJ-12, MED-5, INT-18 | Facets: below-final, missing state, stale, needs-listening |
| RUN-1…3 | Generation/judge jobs as Runs with producing/consuming links |
| INT-7, INT-11 | Export/`--check` and loc tables as first-class actions |
| INT-16, MED-8 | Candidate contact sheet + tip vs challenger |
| INT-17, MED-8 | Listening pane (not vision UI) for stems/music |
| VID-1…8 | Cutscene/animation review stays Editorial — same production, peer pane |
| VID-8 / MED analogue | Candidate A/B and version tip on same media identity |

---

## Feature gaps (today → needed)

| Area | Have today | Gap |
|------|------------|-----|
| Entity kinds | Fixed story kinds (`character`, `setting`, `biome`, …) | Project-defined game kinds + required state slots (#1) |
| Import | FOLK bridge ingest; sprite SVG/raster game mode | Round-trip import of PBD/BR manifests with provenance (#2) |
| Media measure | Images + sprite sheets in game mode | SVG / LOD-3D / audio measurements for contracts (#3) |
| Contracts | Ad-hoc FOLK gates; BR verify lives in-game | Data contracts + `verify` that gates promotion (#4) |
| Programmatic API | Sync `POST /tools/execute`; hard-coded principals | Client lib, async jobs, tokens, budgets, workers (#5) |
| Generation | FOLK-owned Comfy/OpenAI (`folk.*`); PBD/BR own clients | Shared `gen.*` backends; no per-game HTTP clients (#6) |
| Host tools | `curioshelf.tools` imports `folk`/`sprites` in-tree | Entry-point / `curioshelf.json` plugins per project (#7) |
| Candidates / locks | FOLK questions + concept lock DAG | Per-cell candidate/judge/select + lock fan-out for games (#8) |
| Staleness | Artifact `depends_on` / `stale`; CMS `stale` op | Auto-record deps on produce; `regenerate --stale` (#9) |
| Export | Generic CMS export; FOLK packages on disk | Game-layout exporters + packs + `export --check` (#10) |
| Avatars | PBD/BR builders in game repos | Recipe entities + render cells + roster sheets (#11) |
| Localization | — | String entities, language cells, translate/judge/export (#13) |
| Audio | — | `submediant.*` tools, music/effect checks, listening review (#14) |
| Roles (OpenAI) | FOLK June-style casual/reason/advisory matrix | Same lanes power `gen.judge` / `gen.complete` under #6 |

**Principles (from #12):** no game runtime dependency on CurioShelf; headless CI/agent;
reproducible recipes; secrets never in repos/logs/jobs; originals-only judging.

---

## Personas

| Persona | Role | Jurisdiction |
|---------|------|--------------|
| **Mina Ashton** | Asset librarian — import, CAS, package completeness | register artifacts; no creative approve |
| **Jules Mayhew** | Platform — tools, jobs, workers, adapters | platform; no creative approve |
| **Stephen Mayhew** | Authz / tokens / secret surfaces | platform |
| **Quinn Avery** | Independent judge (vision / checklist) | propose QA only; cannot promote finals |
| **CI Agent** | Service principal `ci` | scoped token; `backend=mock` in PR; live on workers |
| **Coding Agent** | Service principal `agent` | same surface as CI; never prints secrets |
| **PBD Art Lead** | Pale Blue Dot art owner | approve PBD cells / locks |
| **BR Pipeline** | Boulder Roll asset owner | approve BR contracts / exports |
| **FOLK Host** | FOLK as one registered host (Rafe/Carter/Harlan lanes stay FOLK-side) | FOLK project tools only |

---

## Implementation milestones

Ship **whole product slices**, not isolated stories. A milestone is done when its
stories’ runnable YAML stages pass on **product verbs** (StudioDesk / CmsHarness /
host tools humans and agents actually use). Do not add test-only register/open
hooks that have no Studio/CLI twin.

| Milestone | Product slice | Stories (implement together) | Issues |
|-----------|---------------|------------------------------|--------|
| **M1** | Kind library + completeness | GA-01, GA-02, GA-UX-01, GA-UX-02 | #1 |
| **M2** | Manifest round-trip + image measure + export | GA-03…GA-08, GA-UX-03 | #2, #3 (images), #10 |
| **M3** | Host plugins + headless drive | GA-09…GA-15, GA-UX-04 | #5, #7 |
| **M4** | Match-3 regen loop (gen/judge/select/verify/stale) | GA-16…GA-27, GA-UX-05 | #4, #6, #8, #9 |
| **M5** | Packs, 3D/SVG, avatars, FOLK fan-out | GA-28…GA-33 | #3 (3D/SVG), #8, #10, #11 |
| **M6** | Localization + audio | GA-34…GA-41, GA-UX-06, GA-UX-07 | #13, #14 |
| **M7** | Acquire + bind (upload / txt2img / img2img / join) | GA-M7, GA-M7-img2img | #6, #12 |
| **M8** | Scene3D materials / meshes / compounds + preview | GA-M8 | #3, #12 |

**Verb rule:** every `steps[].do` verb must be a product action (same surface as
`/api/v1/studio/do`, CMS ops, or registered host tools). Narratives walk personas
through that surface. Observing chrome (`observe`) is the proof — not a parallel
test API. Hosts call the same layer from Python (`curioshelf.host`) or YAML
(`run_yaml` / `python -m curioshelf.host.script`) — see
[HOST_ACTION_LAYER.md](HOST_ACTION_LAYER.md).

Runnable stages: `tests/stories/suites/game_assets/stages/` (`milestone:` field).

Tracking: [#12](https://github.com/rl337/curioshelf/issues/12).

---

## Story index

### M1 — Kind library + completeness (#1)

| ID | Persona | Title | Priority | Stage |
|----|---------|-------|----------|-------|
| `GA-01` | Mina | Declare project game kinds and required state slots | P0 | `010_ga_01_…` |
| `GA-02` | Mina | Query completeness / below-status for a kind | P0 | `020_ga_02_…` |
| `GA-UX-01` | PBD Art Lead | Kind library + sticky inspector beside peer kinds | P0 | `030_ga_ux_01_…` |
| `GA-UX-02` | Mina | Completeness board with facets | P0 | `040_ga_ux_02_…` |

### M2 — Manifest round-trip + measure + export (#2, #3 images, #10)

| ID | Persona | Title | Priority |
|----|---------|-------|----------|
| `GA-03` | Mina | Measure PNG / sprite-strip artifacts | P0 |
| `GA-04` | Mina | Import Pale Blue Dot asset manifest with provenance | P0 |
| `GA-05` | BR Pipeline | Import Boulder Roll authoring manifests with provenance | P0 |
| `GA-06` | Mina | Re-import is idempotent (dedupe unchanged bytes) | P0 |
| `GA-07` | Jules | Export PBD layout deterministically from a ref/tag | P0 |
| `GA-08` | CI Agent | `export --check` fails on drift | P0 |
| `GA-UX-03` | PBD Art Lead | Cell/detail task surface; Preview at game size | P0 |

### M3 — Host plugins + headless drive (#5, #7)

| ID | Persona | Title | Priority |
|----|---------|-------|----------|
| `GA-09` | Jules | Register host tools via project entry points | P0 |
| `GA-10` | FOLK Host | FOLK tools load as `folk.*` plugins | P0 |
| `GA-11` | Jules | Python client + headless CLI for tools and jobs | P0 |
| `GA-12` | Jules | Async jobs with status, cancel, retry | P0 |
| `GA-13` | Stephen | Project-scoped API tokens for `ci` / `agent` | P0 |
| `GA-14` | CI Agent | Full loop under `backend=mock` | P0 |
| `GA-15` | Jules | Remote workers pull jobs | P1 |
| `GA-UX-04` | Jules | Generation/judge jobs appear as Runs | P0 |

### M4 — Match-3 regen loop (#4, #6, #8, #9)

| ID | Persona | Title | Priority |
|----|---------|-------|----------|
| `GA-16`…`GA-18` | Jules / Quinn / Stephen | Shared `gen.*` + secrets | P0 |
| `GA-19`…`GA-22` | PBD / Quinn | Candidates, judge, select, re-queue | P0 |
| `GA-23`…`GA-24` | BR / Mina | Contracts + promote gate | P0 |
| `GA-25`…`GA-27` | Jules / PBD | Stale graph, regenerate, pin | P0/P1 |
| `GA-UX-05` | Quinn | Candidate contact sheet | P0 |

### M5 — Packs, 3D/SVG, avatars, FOLK fan-out

| ID | Persona | Title | Priority |
|----|---------|-------|----------|
| `GA-28`…`GA-33` | BR / Mina / Jules / PBD / FOLK | Measure 3D/SVG, packs, avatars, lock fan-out | P1 |

### M6 — Localization + audio (#13, #14)

| ID | Persona | Title | Priority |
|----|---------|-------|----------|
| `GA-34`…`GA-41` | Mina / Jules / PBD / CI | Loc + submediant + listening | P2 |
| `GA-UX-06` | PBD Art Lead | Listening-review pane | P1 |
| `GA-UX-07` | PBD Art Lead | Localization table browse | P1 |

### M7 — Acquire + bind (host raster path)

| ID | Persona | Title | Priority | Stage |
|----|---------|-------|----------|-------|
| `GA-M7` | PBD Art Lead | Upload, produce×N, join tip | P0 | `160_ga_m7_acquire_bind` |
| `GA-M7-img2img` | PBD Art Lead | img2img distinct from txt2img | P0 | `170_ga_m7_img2img` |

Injectable image-model profiles (`qwen-image-2512-lightning`, `sdxl-match3`, …).
`produce_cell` is txt2img only; `img2img` redraws from source digest/path/cell tip.

### M8 — Scene3D objects → pod + previews

| ID | Persona | Title | Priority | Stage |
|----|---------|-------|----------|-------|
| `GA-M8` | PBD Art Lead | Material / mesh / textured / compound + preview | P0 | `180_ga_m8_scene3d` |

```text
texture → material → mesh → textured_mesh → compound(pod)
                              ↘ render_preview → bound preview tip
```

---

## Story shape (MechaHarness-aligned)

Every story below follows the MechaHarness acceptance shape
(`mechaharness/docs/guides/authoring-user-stories.md` / `.cursor/skills/user-stories`):

1. **Narrative** — self-contained human-readable walk (who, goal, what they do, what proves done).
2. **Implementation** — design / module / surface details that fulfill the story (not the narrative).
3. **QA** — what to verify to mark the story done (MechaHarness *validation*; includes negative checks).

Optional: **Cites**, **Test** module path when known.

Runnable stages: `curioshelf/tests/stories/suites/<suite>/stages/*.yaml` driven by
`StudioHarness` (`tests/stories/test_user_stories.py`). Group by **milestone** (M1–M8);
each stage’s `steps[].do` verbs must be product-facing (see § Implementation milestones).
The same YAML step shape is the host scripting API (`curioshelf.host.run_yaml`).

## Stories

### `GA-UX-01` — Kind library + sticky inspector beside peer kinds

**Persona:** PBD Art Lead  
**Cites:** IA-4, INT-1, INT-4; coexistence; #1, #12

PBD Art Lead opens a Pale Blue Dot universe that already holds cutscenes and story
entities. They need match-3 pieces and recipes to browse like any other production
object — Articy/Unity Content Browser style — not a file dump and not a game-only
drawer. They filter by kind, select a piece, and keep a sticky inspector with status,
required states, and primary preview while scanning the list. Opening a cutscene in
the same universe must still land on VID panes.

#### Implementation

Product verbs: `show_tool interactive`, `select_structure`, `open_document` (sticky
inspector). Services via ``curioshelf.di`` (`ProjectKindsStore`, `CompletenessService`).
Editorial/Media stay peer tools. Stage: `030_ga_ux_01_kind_library_inspector.yaml`.

#### QA

- [ ] Project game kinds appear in shared browse alongside peer kinds
- [ ] Selecting a row keeps inspector open (status, required states, primary preview)
- [ ] No whole-record JSON as the default detail
- [ ] Editorial/Media peer tools remain; kinds not hidden when switching lenses
- [ ] Game assets are not nested only under FOLK or as children of Media
- [ ] No universe “game mode” / “media mode” that hides peer components

**Test:** `tests/stories/suites/game_assets/stages/030_ga_ux_01_kind_library_inspector.yaml` (M1)

---

### `GA-UX-02` — Completeness board with facets

**Persona:** Mina Ashton  
**Cites:** OBJ-1, OBJ-12, MED-5, INT-6, INT-18; #1

Mina needs an honest overnight queue: what is below final, missing a required state,
stale, or pinned-stale. Completeness must be a Studio browse node with facet counts,
not a CLI-only report she pastes into Slack.

#### Implementation

Product verb `open_facet` + injected `CompletenessService` (same counters as
`query_completeness`). Empty facet sets `empty_next_action` (OBJ-9). Stage:
`040_ga_ux_02_completeness_board.yaml`.

#### QA

- [ ] Facets include below-final, missing required state, stale, pinned-stale, needs-review
- [ ] Empty state names the next action
- [ ] Facet counts match `query_completeness` / CLI twin

**Test:** `tests/stories/suites/game_assets/stages/040_ga_ux_02_completeness_board.yaml` (M1)
---

### `GA-UX-03` — Cell detail as task surface; Preview at game size

**Persona:** PBD Art Lead  
**Cites:** OBJ-2, OBJ-3, MED-2; #3

PBD Art Lead opens a 64×64 match-3 cell and must see whether it reads at game size
without downloading JSON or opening an external viewer. Detail is a task surface:
progressive tabs, Preview with measured size, status distinct from review stage.

#### Implementation

OBJ-2/OBJ-3 tabs only when applicable: Attributes · Media · Runs · Draft/Canonical ·
Preview. Preview uses measurement / contact strip (MED-2); processing status visible.
Status chip orthogonal to review stage (OBJ-6).

#### QA

- [ ] Applicable tabs only; no default JSON dump
- [ ] Preview shows measured game-size art / contact strip
- [ ] Status chip and review stage separately labeled
- [ ] Missing measurement surfaces as actionable chrome when template requires it

---

### `GA-UX-04` — Generation/judge jobs as Runs

**Persona:** Jules Mayhew  
**Cites:** RUN-1…3, WF-1; #5

Jules runs generate/judge/export for agents and humans. Both need one activity
grammar: jobs appear as Runs with status, tool/kind, timestamps, and links to
cells/media produced or consumed — not a raw-log-only console.

#### Implementation

Runs list + detail (RUN-1…3); Workflows entry for promote/review/export (WF-1).
Same status vocabulary as content where possible. Headless job API is the twin of
this chrome (GA-12).

#### QA

- [ ] Run row shows status, tool/kind, timestamps
- [ ] Detail opens without raw-log-only UI
- [ ] Links to producing/consuming cells/media
- [ ] Status vocabulary aligned with content where possible

---

### `GA-UX-05` — Candidate contact sheet + keyboard review

**Persona:** Quinn Avery  
**Cites:** MED-1, MED-8, INT-16, OBJ-8, IA-8; #8

Quinn reviews image candidates for a cell the way a DAM would: contact sheet, current
tip beside challenger, keyboard approve/reject/next. This is peer to VID A/B for
timed media — not a replacement for cutscene review.

#### Implementation

Shared MED/OBJ contact-sheet pattern (INT-16, MED-8). Version tip on same media
identity. Permissions-aware chrome (OBJ-8); keyboard accelerators (IA-8). Comments
required on reject override.

#### QA

- [ ] Category contact sheet; candidates beside current tip
- [ ] Keys: approve / reject / next / prev; comment required on reject override
- [ ] Unauthorized principals cannot promote (hidden/disabled)
- [ ] Cutscene/anim still uses VID panes when that is the primary goal
- [ ] Selection is not API-only; contact sheet is not the only UI for all media kinds

---

### `GA-UX-06` — Listening-review pane distinct from image and VID

**Persona:** PBD Art Lead  
**Cites:** MED-2, MED-8, INT-17; #14

PBD Art Lead accepts music/SFX stems by listening — waveform, A/B vs tip, stem
mute/solo — not by staring at an image contact sheet or scrubbing a cutscene timeline.

#### Implementation

Type-specific listening pane (INT-17 / MED-8), peer to VID and contact sheet.
Accept/reject writes status-ladder evidence; review stage stays orthogonal (OBJ-6).

#### QA

- [ ] Player + waveform; A/B vs current tip; per-stem mute/solo
- [ ] Accept/reject records ladder evidence
- [ ] Image contact-sheet and VID timecode are not the only audio UI

---

### `GA-UX-07` — Localization table browse (source | target | status | wave)

**Persona:** PBD Art Lead  
**Cites:** INT-11, CPY-1/6; #13

PBD Art Lead reviews translations in a source|target|status|wave table with stale and
wave filters — Interactive table practice (INT-11), not a JSON overlay diff and not
video-timecode comments.

#### Implementation

INT-11 localization table; field-anchored notes if used (CPY-7 pattern). Pseudo-locale
and context/screenshot preview when present. Stale marking owned with GA-36.

#### QA

- [ ] Filters: stale, wave, status; inline edit + approve
- [ ] Context/screenshot preview when present
- [ ] Pseudo-locale preview available
- [ ] Not Media-only; not video-timecode comment UX

---

### `GA-01` — Declare project game kinds and required state slots

**Persona:** Mina Ashton  
**Cites:** #1; INT-1; GA-UX-01

Mina onboards Pale Blue Dot without forking CurioShelf. In project config she declares
kinds such as match3-piece and chain-tier with required state slots and media
expectations. Creating an entity materializes those cells; story kinds remain available
beside them; Interactive filters show the new kinds.

#### Implementation

Product verbs: `declare_kinds` (writes `curioshelf.json` kinds + ladder),
`create_entity`, `show_tool interactive`, `select_structure`, `open_document`
(shared inspector — not a kind-only open). Templates: required states, media
expectations, metadata keys. No CurioShelf code edit for new host kinds (GA-UX-01).

#### QA

- [ ] All 17 PBD categories and one BR model kind expressible without CurioShelf code edits
- [ ] Status ladder configurable
- [ ] Tier / palette / size metadata attachable per entity
- [ ] Library/inspector browse works for new kinds
- [ ] Unknown kind rejected without a project declaration path is a failure
- [ ] Missing required state must not report complete

**Test:** `tests/stories/suites/game_assets/stages/010_ga_01_project_kinds.yaml` (milestone M1)

---

### `GA-02` — Query completeness / below-status for a kind

**Persona:** Mina Ashton  
**Cites:** #1; GA-UX-02; OBJ-12, MED-5

Mina asks which match3-piece entities are below final or missing a required state.
The same answer must come from CLI, REST, Python client, and Studio facets so overnight
jobs and Interactive boards stay honest.

#### Implementation

Product verb `query_completeness(kind, below, missing_state)`;
`observe.completeness_facets` uses the same counters (GA-UX-02). Empty facet explains
next action (OBJ-9). CLI/`ls --kind … --below` is a later twin of this verb — not a
parallel test API.

#### QA

- [ ] `query_completeness` / `ls --kind match3-piece --below final` returns correct ids
- [ ] Completeness counts per kind available to Studio facets / smart collections
- [ ] Empty facet explains next action
- [ ] Must not silently ignore project kinds; must not be CLI-only

**Test:** `tests/stories/suites/game_assets/stages/020_ga_02_completeness_query.yaml` (milestone M1)
---

### `GA-03` — Measure PNG / sprite-strip artifacts

**Persona:** Mina Ashton  
**Cites:** #3 images-first; GA-UX-03; MED-2, INT-6

On ingest or produce, Mina needs PNG and sprite-strip measurements so contracts can
check size, frames, and alpha — and so Preview can show game-size proof without
opening JSON.

#### Implementation

Measurement record on artifact: pixel size, frame count/size, alpha, non-transparent
bbox. Contact-sheet / game-size preview for Studio Preview tab. Align with PBD
AssetManifestTests for match-3 pieces. Gate promote when template requires measurement.

#### QA

- [ ] Measurement record fields present
- [ ] Contact-sheet / game-size preview in Studio Preview
- [ ] Matches PBD AssetManifestTests expectations for match-3 pieces
- [ ] Missing measurement is actionable chrome; no silent promote; no JSON-as-preview

---

### `GA-04` — Import Pale Blue Dot asset manifest with provenance

**Persona:** Mina Ashton  
**Cites:** #2

Before any regenerate, Mina imports PBD’s Assets/manifest.json tree so CurioShelf
holds shipping truth: entities, states, bytes, and provenance (repo/commit, paths,
hashes, generator fields). Hand-made and intermediate vectors must be marked so regen
cannot overwrite without consent.

#### Implementation

Host import tool maps manifest → entities/states/artifacts; CAS register with
provenance attributes; progress for large kits; distinguish hand-made / intermediate
vs generated.

#### QA

- [ ] 195 PBD entries import in one staging commit with progress
- [ ] Provenance queryable per artifact
- [ ] Intermediate/hand-made distinguishable from generated
- [ ] Import without sha256/path provenance must not be accepted as final

---

### `GA-05` — Import Boulder Roll authoring manifests with provenance

**Persona:** BR Pipeline  
**Cites:** #2

BR Pipeline imports authoring/assets/*.manifest.json preserving contracts, seeds, and
generator hashes so verify stays continuous with today’s in-game pipeline.

#### Implementation

BR host import: contract, recipe, seed, generator sha256, export sha256s retained;
CourseAssets bytes in CAS with stable ids.

#### QA

- [ ] Contract, recipe, seed, generator sha256, export sha256s retained
- [ ] CourseAssets bytes land in CAS with stable ids

---

### `GA-06` — Re-import is idempotent (dedupe unchanged bytes)

**Persona:** Mina Ashton  
**Cites:** #2

Mina re-imports a large kit after a small change. Unchanged CAS bytes must dedupe;
only deltas commit so refresh stays cheap.

#### Implementation

Content-addressed store + staging commit logic: no commit when unchanged; single-file
change yields a commit containing only that delta.

#### QA

- [ ] Second import creates no commit when nothing changed
- [ ] Changed file alone appears in the new commit

---

### `GA-07` — Export PBD layout deterministically from a ref/tag

**Persona:** Jules Mayhew  
**Cites:** #10; INT-7, INT-10

Jules exports a CurioShelf ref/tag into Pale Blue Dot’s on-disk layout so the game
never talks to CurioShelf at runtime. Export is a first-class Studio/Workflows action
with immutable tip/badge semantics — not a buried shell one-liner.

#### Implementation

Deterministic PBD exporter: Assets/manifest.json + raster/vector/audio paths; sorted
JSON; stable PNG encoding; deleted ids removed from tree. Workflows Export on
release/ref (INT-7/10). Game unit/screenshot tests remain the external proof.

#### QA

- [ ] Deterministic manifest + asset paths
- [ ] Sorted JSON; stable PNG encoding; removed ids deleted
- [ ] Fresh export + game unit/screenshot tests pass unchanged
- [ ] Studio/Workflows exposes Export on the release/ref
- [ ] Promote/export keeps immutable tip/badge; no silent history rewrite
- [ ] No timestamp/unsorted-key noise; not shell-only documentation

---

### `GA-08` — export --check fails on drift

**Persona:** CI Agent  
**Cites:** #10; INT-7; HI headless parity

CI Agent compares the game repo to a CurioShelf ref without writing. Hand edits and
missed exports must fail CI with actionable paths. The same check runs as a dry-run
Run from Studio/Workflows.

#### Implementation

export --check (read-only diff); non-zero exit on drift; Studio dry-run Run twin
showing status + path list (not log-only).

#### QA

- [ ] Exit non-zero on drift with actionable paths
- [ ] Clean when export matches
- [ ] Invokable from Studio/Workflows as dry-run Run
- [ ] Must not exist only as an undocumented CLI flag

---

### `GA-09` — Register host tools via project entry points

**Persona:** Jules Mayhew  
**Cites:** #7

Jules registers PBD/BR/FOLK tools via entry points or curioshelf.json so host tools
appear without editing CurioShelf imports. PBD submodule declares tools; they show in
GET /tools and Studio with zero CurioShelf diff.

#### Implementation

Plugin discovery: entry points / curioshelf.json; namespaces pbd.*, boulderroll.*,
folk.*. Host context: repo root, config, backend, scratch, artifact registration.
Tools honor dry_run and backend=mock (or declare pure/deterministic).

#### QA

- [ ] Namespace per project
- [ ] Host context fields supplied
- [ ] dry_run and backend=mock honored (or pure/deterministic declared)
- [ ] PBD tools in GET /tools and Studio with zero CurioShelf diff
- [ ] Heuristic FOLK-only repo-root search must not remain the only path

---

### `GA-10` — FOLK tools load as folk.* plugins

**Persona:** FOLK Host  
**Cites:** #7, #6

FOLK Host loads existing folk.* Comfy/inference tools through the plugin mechanism so
FOLK is not a special case hard-imported inside CurioShelf, while pipelines still call
run_asset_op / judge_text successfully.

#### Implementation

Migrate in-tree folk/sprites imports to thin built-in or plugin; preserve
run_asset_op / judge_text call paths; align with gen.* delegation (GA-16/17).

#### QA

- [ ] Hard import of folk/sprites removed or reduced to thin built-in
- [ ] FOLK pipelines still call run_asset_op / judge_text successfully

---

### `GA-11` — Python client + headless CLI for tools and jobs

**Persona:** Jules Mayhew  
**Cites:** #5

Jules installs a Python client and uses CLI parity for ops/tools/jobs so agents work
headless without PySide6 — against a local path or server URL.

#### Implementation

Installable client library; CLI with --json and documented exit codes; local path or
URL transport. Studio verbs keep headless twins (HI principle 9).

#### QA

- [ ] Client works against local path or server URL
- [ ] --json + documented exit codes for tools and jobs

---

### `GA-12` — Async jobs with status, cancel, retry

**Persona:** Jules Mayhew  
**Cites:** #5

Jules submits a minute-long Comfy/judge batch and gets a job_id immediately. HTTP
request lifetime must not be the generation lifetime. He polls status, cancels,
retries, and relies on idempotency and budgets.

#### Implementation

Async job queue: POST returns job_id; GET /jobs/{id} status/progress/log tail/result
artifact ids; cancel/retry; list/filter; idempotency key; budget_exceeded clean stop.
Runs chrome (GA-UX-04) surfaces the same jobs.

#### QA

- [ ] GET /jobs/{id} status, progress, log tail, result artifact ids
- [ ] Cancel / retry; list/filter by project/tool
- [ ] Idempotency key returns existing job/artifact for same recipe+seed+inputs
- [ ] Budget exceeded stops cleanly (budget_exceeded)

---

### `GA-13` — Project-scoped API tokens for ci / agent

**Persona:** Stephen Mayhew  
**Cites:** #5

Stephen configures principals and project-scoped API tokens for ci and agent so
hard-coded authz is not the only gate. Tokens come from env/file only — never argv
or logs.

#### Implementation

Token authn/authz: scope by project + jurisdiction; redact from errors/job records;
env/file injection only.

#### QA

- [ ] Tokens from env/file only; never argv or logs
- [ ] Scope by project + jurisdiction
- [ ] Token must not appear in job records or error strings

---

### `GA-14` — Full loop under backend=mock without GPU or keys

**Persona:** CI Agent  
**Cites:** #5, #6, #8, #10

From a fresh game checkout, CI Agent runs submit → judge → select → export under
backend=mock with a scoped token and client so PRs exercise the loop without GPU or
live keys. Mock path is deterministic.

#### Implementation

Scripted mock backends for gen/judge/export; documented CI entry script; deterministic
fixtures.

#### QA

- [ ] Script from fresh game checkout with token + client completes the loop
- [ ] Mock path deterministic

---

### `GA-15` — Remote workers pull jobs for reachable backends

**Persona:** Jules Mayhew  
**Cites:** #5

Jules runs Mac/LAN workers that pull jobs for Comfy/Blender backends the server cannot
reach. Generation still queues centrally; workers advertise backends; secrets resolve
worker-locally.

#### Implementation

Worker agent: advertise backends, pull compatible jobs, local secret resolution.
Server payloads must not embed OpenAI keys beyond worker-local resolution.

#### QA

- [ ] Worker advertises backends; pulls compatible jobs
- [ ] Server never embeds OpenAI keys in pulled payload beyond worker-local resolution

---

### `GA-16` — Shared gen.comfy.* against versioned graph templates

**Persona:** Jules Mayhew  
**Cites:** #6

Jules drives Comfy through gen.comfy.* (health, submit template, collect, upload,
fetch) so FOLK and PBD stop shipping separate Comfy clients. Graph templates are
versioned data in CurioShelf.

#### Implementation

Shared gen.comfy tool family; templates as versioned CMS data; model filenames on
artifacts; FOLK lock gen and PBD refs materials call gen.*.

#### QA

- [ ] Graph templates versioned data in CurioShelf (not only code)
- [ ] Model filenames recorded on artifacts
- [ ] FOLK lock generation and PBD refs materials run on gen.*

---

### `GA-17` — Shared gen.judge / gen.complete with cache, budget, mock

**Persona:** Quinn Avery  
**Cites:** #6; FOLK OpenAI role matrix

Quinn judges and completes through shared gen.judge / gen.complete so checklists,
JSON Schema judges, caches, and budgets are one path across hosts. Advisory roles
never run as routine work.

#### Implementation

gen.judge / gen.complete: content-hash cache; call budgets; parallel workers;
backend=mock deterministic scores; FOLK folk.inference.* delegates to gen.*;
casual/reason/advisory role resolution.

#### QA

- [ ] Cache by content hash; honour budgets; parallel workers configurable
- [ ] backend=mock returns deterministic fake scores
- [ ] FOLK judge/complete delegates to gen.*
- [ ] Role resolution respects casual/reason/advisory (advisory never routine)

---

### `GA-18` — Secrets only from env-file path or keychain; redacted errors

**Persona:** Stephen Mayhew  
**Cites:** #6

Stephen requires OpenAI and other keys only from a named env-file path or OS keychain
on the worker so secrets never appear in args, jobs, logs, DB, or exports.

#### Implementation

Secret resolver on worker; redaction middleware on errors and job serialization;
forbid argv/env-dump of secrets.

#### QA

- [ ] Redacted errors
- [ ] Job record has no secret fields

---

### `GA-19` — Open a per-cell generation question with N candidates

**Persona:** PBD Art Lead  
**Cites:** #8

PBD Art Lead starts a generation job that opens one question per cell with N seeded
candidates — FOLK’s candidate model for match-3 pieces without FOLK-only paths
(e.g. junk-burnt-wire / still cells).

#### Implementation

CreativeQuestion / candidate set per cell; payload names recipe, seeds, template
criteria; host-agnostic lock/candidate mechanism.

#### QA

- [ ] Question payload names recipe, seeds, template criteria
- [ ] Works for junk-burnt-wire / still style cells

---

### `GA-20` — Judge candidates on template criteria including originality

**Persona:** Quinn Avery  
**Cites:** #8

Quinn judges candidates on template criteria including originality so likeness to
existing IP fails closed. Auto-promote is forbidden when originality is missing.

#### Implementation

Criteria as data per template (64px readable, sibling silhouette, transparent bg,
style sheet, originality, …); structured scores via gen.judge (GA-17).

#### QA

- [ ] Criteria as data per template
- [ ] Structured scores via gen.judge
- [ ] Auto-promote when originality check missing is a failure

---

### `GA-21` — Auto-select or human-select; Studio contact sheet

**Persona:** PBD Art Lead  
**Cites:** #8; GA-UX-05; MED-1, OBJ-6

PBD Art Lead uses selection policy (auto above threshold vs human) and a Studio
contact sheet so review matches today’s PBD category sheets and DAM practice —
not a JSON score table.

#### Implementation

Policy config + GA-UX-05 contact sheet; tip vs challenger on same identity; review
stage chip distinct from status ladder; overrides with actor + reason.

#### QA

- [ ] Side-by-side candidates vs current artifact
- [ ] Approve/reject with comment; keyboard-driven
- [ ] Overrides recorded with actor + reason
- [ ] Review stage chip distinct from placeholder→final ladder
- [ ] Contact sheet is the primary review UI — not a JSON score table

---

### `GA-22` — Reject one cell re-queues only that cell

**Persona:** PBD Art Lead  
**Cites:** #8

After a category batch, PBD Art Lead rejects one piece and expects only that cell to
re-queue — not a wholesale category restart.

#### Implementation

Per-cell job graph; reject → enqueue single cell; batch orchestration keeps siblings.

#### QA

- [ ] One match3-piece category run: 4 candidates × piece → judge → select → sheet
- [ ] Single reject → single cell job

---

### `GA-23` — Declare contracts as data; verify fails with rule ids

**Persona:** BR Pipeline  
**Cites:** #4

BR Pipeline declares contracts as data and re-measures with verify so LOD budgets and
sprite sizes fail with stable rule ids suitable for CI.

#### Implementation

Data contracts + verify runner; rule ids e.g. [asset.lods]; BR broadleaf + PBD match-3
as first consumers; non-zero exit for CI.

#### QA

- [ ] BR broadleaf + PBD match-3 verify via data contracts
- [ ] Oversized LOD fails e.g. [asset.lods]
- [ ] Exit non-zero for CI

---

### `GA-24` — Promotion requires passing verify evidence

**Persona:** Mina Ashton  
**Cites:** #4

Mina cannot promote to rendered/final without passing verify evidence recorded on the
commit — status ladders must mean something.

#### Implementation

Promote gate checks verify evidence; pluggable validators via host tools; evidence on
commit metadata.

#### QA

- [ ] Evidence recorded on the commit
- [ ] Pluggable validators via host tools allowed
- [ ] Promote blocked without passing evidence

---

### `GA-25` — Produce records dependency graph automatically

**Persona:** Jules Mayhew  
**Cites:** #9

Every produce job Jules runs records graph/recipe/seed/tool/version/input artifact
deps so staleness is automatic — no hand-edited depends_on.

#### Implementation

Produce hook writes depends_on; stale op lists artifacts/cells with reasons.

#### QA

- [ ] depends_on populated without hand editing
- [ ] stale lists artifacts/cells with reasons

---

### `GA-26` — regenerate --stale rebuilds only the affected chain

**Persona:** Jules Mayhew  
**Cites:** #9

Jules runs regenerate --stale [--kind] [--budget] after a material prompt change and
expects only the affected chain (e.g. burnt material → piece → still → strip) to
rebuild in dependency order — not the whole world.

#### Implementation

Topological regenerate; deterministic gens re-run; generative gens re-enter
candidates/judge unless policy keeps seed.

#### QA

- [ ] Changing burnt material prompt marks material → piece → still → strip stale only
- [ ] Deterministic gens re-run; generative gens re-enter candidates/judge unless policy keeps seed

---

### `GA-27` — Pin hand-approved finals against auto-replace

**Persona:** PBD Art Lead  
**Cites:** #9

PBD Art Lead pins a hand-approved final so it reports stale when upstream changes but
is not auto-replaced unless force is explicit.

#### Implementation

Pin flag on cell/artifact; stale report shows pin; regenerate --stale skips pinned
unless --force.

#### QA

- [ ] Pin visible in stale report
- [ ] regenerate --stale skips pinned unless forced

---

### `GA-28` — Measure OBJ/GLB LODs, pivot, materials

**Persona:** BR Pipeline  
**Cites:** #3

BR Pipeline measures OBJ/GLB (triangles/LOD, bounds, pivot, materials, morphs, joints)
so BR contracts move into CurioShelf verify, with turntable Preview in Studio.

#### Implementation

3D measurement extractor; align asset_pipeline.py verify for broadleaf; Studio
turntable preview.

#### QA

- [ ] Matches asset_pipeline.py verify for broadleaf tree
- [ ] Turntable preview available in Studio

---

### `GA-29` — Measure SVG palette slots + raster preview

**Persona:** Mina Ashton  
**Cites:** #3

Mina measures SVG viewBox, parse warnings, and palette-slot usage so vector fallbacks
stay contract-safe, with raster preview at game size.

#### Implementation

SVG measure: viewBox, warnings, slots 0–3; rasterize preview at game size for Studio.

#### QA

- [ ] Slots 0–3 detectable; raster preview at game size

---

### `GA-30` — Multi-pack releases with deps and language overlays

**Persona:** Jules Mayhew  
**Cites:** #10; INT-2, INT-10; HI data vs delivery

Jules defines releases as packs (base, chapter/biome, language overlays) with manifests
and deps so downloadable content matches PBD/BR plans and CCD-style promote. Packs are
composition units, not catalog cells.

#### Implementation

Pack/release model (INT-2/10): version + dependency graph; overlay resolution
chapter→language→region; immutable manifest per tag; Workflows promote; badge/channel
in inspector.

#### QA

- [ ] Pack version + dependency graph
- [ ] Language overlay resolution: chapter → language → region
- [ ] Immutable release manifest per tag
- [ ] Packs/releases browse as composition units; badge/channel visible
- [ ] Promote is explicit Workflows action; no silent tip rewrite

---

### `GA-31` — Avatar recipes as entities; renders as dependent cells

**Persona:** PBD Art Lead  
**Cites:** #11

PBD Art Lead authors avatar/NPC recipes as entities with GLB/turnaround/portrait/map
renders as dependent cells so both games share one builder workflow.

#### Implementation

Recipe entity + schema per body plan; seed when frozen; render cells depend on recipe
+ builder version (GA-25); audits (topology, IoU, anatomy) gate promotion.

#### QA

- [ ] Recipe JSON schema per body plan; seed recorded when frozen
- [ ] Renders depend on recipe + builder version
- [ ] Audits gate promotion

---

### `GA-32` — Import NPC roster → recipe sheet → export unchanged

**Persona:** Mina Ashton  
**Cites:** #11

Mina imports PBD docs/design/npcs.json as recipes, renders via pbd.avatar.*, and
exports unchanged so NPC sheets stay continuous.

#### Implementation

Roster import → recipe entities → captioned Studio sheet; export round-trip; pbd.avatar.*
host tools.

#### QA

- [ ] Roster entity → captioned Studio sheet
- [ ] Export round-trip clean

---

### `GA-33` — Character lock fan-out (turnaround / emotions / portraits)

**Persona:** FOLK Host  
**Cites:** #8

FOLK Host runs character lock fan-out (turnaround, emotions, portraits, map sprites) on
the shared lock mechanism so the FOLK concept DAG is one template among games.

#### Implementation

Shared lock/fan-out template config; waves per template; lock change marks fan-out
cells stale (GA-25/26).

#### QA

- [ ] Waves configurable per template
- [ ] Lock change marks fan-out cells stale

---

### `GA-34` — Import string entities with context from host extract

**Persona:** Mina Ashton  
**Cites:** #13

Mina imports string entities via a host extract tool (key, English, context, kind,
placeholders, length budget) so localization is entity/cell shaped without CurioShelf
hard-coding the game content schema.

#### Implementation

Host extract → string entities + language cells; PBD’s English texts as first corpus;
schema owned by host.

#### QA

- [ ] PBD’s 613 English texts import with context
- [ ] CurioShelf does not hard-code the game content schema

---

### `GA-35` — gen.translate batches with glossary + placeholder contracts

**Persona:** Jules Mayhew  
**Cites:** #13, #6

Jules runs gen.translate batches for string×language candidates with glossary and
placeholder contracts so machine translation is a normal generation job under shared
budgets/cache/mock.

#### Implementation

gen.translate tool; placeholder match + CLDR plural verify; budgets/cache/mock from
GA-12/17.

#### QA

- [ ] Placeholders must match source; CLDR plural categories enforced in verify
- [ ] Budgets/cache/mock follow #5/#6

---

### `GA-36` — Language-cell review table; stale on English/glossary change

**Persona:** PBD Art Lead  
**Cites:** #13; GA-UX-07; INT-11, CPY-1

PBD Art Lead reviews a per-language Studio table (source beside target) with stale/wave
filters. English or glossary changes mark only affected translations stale; unchanged
strings are never retranslated.

#### Implementation

GA-UX-07 table + stale edges from English/glossary; field-anchored notes; Interactive
browse not Media-only.

#### QA

- [ ] English or glossary change marks only affected translations stale
- [ ] Unchanged strings never retranslated
- [ ] Table is Interactive browse; field-anchored notes if used, not video-timecode comments

---

### `GA-37` — First-wave overlays pass game l10n check under mock

**Persona:** CI Agent  
**Cites:** #13

CI Agent exports first-wave overlays (es, fr, de, it, pt-BR, nl) under mock so
./pbd l10n check and Swift tests pass without live MT spend. export --check catches
overlay drift.

#### Implementation

Deterministic sorted l10n/<lang>.json export; mock translate fixtures; wire to PBD
l10n check + export --check.

#### QA

- [ ] Sorted deterministic l10n/<lang>.json export
- [ ] export --check catches overlay drift
- [ ] Mock path passes ./pbd l10n check and Swift tests

---

### `GA-38` — Measure audio duration, loudness, loop seam

**Persona:** Mina Ashton  
**Cites:** #3, #14

Mina measures audio artifacts (duration, rate, channels, peak/loudness, loop seam) so
music/effect contracts can gate promotion, with waveform preview and playback in Studio.

#### Implementation

Audio measurement extractor; seam check for sample-accurate stems; Studio waveform +
playback (feeds GA-UX-06).

#### QA

- [ ] Waveform preview + playback in Studio
- [ ] Seam check suitable for sample-accurate stems
- [ ] Measurement fields present for contract verify

---

### `GA-39` — submediant.* kit render tools as host jobs

**Persona:** Jules Mayhew  
**Cites:** #14, #7, #5

Jules registers submediant.* host tools (render definition, kit, transcode, listening
preview) so PBD’s kit stays outside CurioShelf but is driven by jobs on workers with
submediant installed.

#### Implementation

Host plugin tools; worker capability advertisement; provenance: source repo/commit,
seed, definition.

#### QA

- [ ] Jobs run on workers with submediant installed
- [ ] Provenance: source repo/commit, seed, definition

---

### `GA-40` — Listening review records acceptance

**Persona:** PBD Art Lead  
**Cites:** #14, #8; GA-UX-06

PBD Art Lead performs Studio listening review (playback, A/B, stem mute/solo,
accept/reject) so audio acceptance is never forced through a vision judge or image
contact sheet. Optional auto pre-screen flags clipping/harsh/silence/near-dupes.

#### Implementation

GA-UX-06 pane + candidate/select flow analogue for audio; ladder evidence; optional
pre-screen heuristics; keyboard accept/reject/next.

#### QA

- [ ] Acceptance recorded as status-ladder evidence (orthogonal to review stage)
- [ ] Optional auto pre-screen flags clipping/harsh/silence/near-dupes
- [ ] Listening pane meets GA-UX-06; keyboard accept/reject/next

---

### `GA-41` — Music/effect verify rules; harmony change marks pitched stems stale

**Persona:** Jules Mayhew  
**Cites:** #14, #9, #4

Jules encodes music/effect verify rules and harmony-base staleness so the known A→C
harmony correction regenerates exactly the pitched material. v4 kit imports and exports
byte-for-byte; mixer tests pass after listening accept.

#### Implementation

Verify rules: tempo/metre/key/alignment/loop/loudness; effect duration/clip/trim/
loudness-within-category; harmony base → pitched dependents stale (GA-25/26); kit
round-trip.

#### QA

- [ ] Tempo/metre/key/alignment/loop/loudness checks per stem set
- [ ] Effect duration/clip/trim/loudness-within-category checks
- [ ] Harmony base change marks only pitched dependents stale
- [ ] v4 kit imports and exports byte-for-byte; mixer tests pass after listening accept

---

## Traceability

| Issue | Stories |
|-------|---------|
| #1 | GA-01, GA-02, GA-UX-01, GA-UX-02 |
| #2 | GA-04, GA-05, GA-06 |
| #3 | GA-03, GA-28, GA-29, GA-38, GA-UX-03 |
| #4 | GA-23, GA-24 |
| #5 | GA-11–GA-15, GA-UX-04 |
| #6 | GA-16–GA-18 |
| #7 | GA-09, GA-10 |
| #8 | GA-19–GA-22, GA-33, GA-UX-05 |
| #9 | GA-25–GA-27 |
| #10 | GA-07, GA-08, GA-30 |
| #11 | GA-31, GA-32 |
| #12 | (tracking — all waves + Wave 0 UX) |
| #13 | GA-34–GA-37, GA-UX-07 |
| #14 | GA-38–GA-41, GA-UX-06 |

| Product surface | Stories |
|-----------------|---------|
| Shared production shell (coexistence) | GA-UX-01…07; peer VID/STU catalogs |
| IA / kind library | GA-UX-01, GA-01 |
| OBJ / facets | GA-UX-02, GA-02 |
| OBJ / Preview | GA-UX-03, GA-03 |
| RUN / workflows | GA-UX-04, GA-11–GA-15 |
| MED / candidate review | GA-UX-05, GA-21, GA-22 |
| Listening / type-specific | GA-UX-06, GA-40 |
| VID cutscene/anim (peer, not GA) | PRODUCT_SURFACE VID-*; foundations STU |
| INT-11 loc tables | GA-UX-07, GA-36 |
| INT-7 / INT-10 export | GA-07, GA-08, GA-30 |
| INT-16 / MED-8 contact sheet | GA-UX-05, GA-21 |
| INT-17 listening | GA-UX-06, GA-40 |
| INT-18 completeness | GA-UX-02, GA-02 |

---

## Out of scope (explicit)

- In-game runtime pack download / CDN (stays in game repos)
- Replacing FOLK narrative/CMS story kinds with game kinds
- Choosing OpenAI `active_generation` via these stories (FOLK role matrix / benchmarks own that)
