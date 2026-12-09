# Host action layer

CurioShelf’s product surface is **StudioDesk verbs** (`curioshelf.studio`) — the
same actions the web UI posts to `/api/v1/studio/do`. Host projects (Pale Blue
Dot, Boulder Roll, FOLK, CI) should call that layer directly: **Python code** or
**YAML scripts**. Do not fork a parallel HTTP client or re-implement CAS/commit
in the game repo.

## Dependency direction

```text
host.jobs / tokens / plugins / assets / gen / scene3d   (leaf services)
        ↑
curioshelf.studio.StudioDesk                            (action layer)
        ↑
curioshelf.di.inject_studio_desk                        (composition root)
        ↑
session / host.client / host.script / web.routes        (adapters)
```

Adapters never construct `StudioDesk(...)` ad-hoc. YAML scripting drives the
**injected** `session.desk`, not the story harness. Leaf host services
(`JobService`, …) import without pulling FastAPI or the desk.

## Surfaces (same verbs)

| Surface | Entry | Typical use |
|---------|-------|-------------|
| Web / agents | `POST /api/v1/studio/do` `{verb, params}` | Studio UI, remote agents |
| In-process desk | `curioshelf.studio.StudioDesk.do` | Library embedding |
| Headless Python | `HeadlessClient` / `PaleBlueDotClient` | PBD/BR/FOLK tools |
| YAML script | `run_yaml` / `python -m curioshelf.host.script` | Pipelines, CI, authoring |
| Acceptance stories | `tests/stories/suites/**/stages/*.yaml` | Product proof (MechaHarness shape) |

## Code (recommended for tools)

```python
from curioshelf.host import HeadlessClient, PaleBlueDotClient, run_yaml

client = PaleBlueDotClient(project_path="/path/to/project")
client.upload_cell(entity_id="junk-burnt-wire", state="still", path="handmade.png")
client.produce_joined_cell(entity_id="junk-burnt-wire", state="strip", n=5)
client.redraw_from_source(
    entity_id="face-0", state="still", source_path="render.png", denoise=0.45
)
client.ensure_scene3d_kinds()
client.create_mesh(entity_id="mesh-crate", size=[20, 14, 12])
client.render_preview(entity_id="pod-cabin-props")
```

`HeadlessClient` methods mirror Studio verbs (`ingest_bytes`, `produce_cell`,
`img2img`, `join_artifacts`, `render_preview`, …). Unknown verbs still work via
`client.desk.do("verb_name", **params)`.

## YAML scripting

Minimal host script:

```yaml
project: /path/to/curioshelf-project
steps:
  - do:
      open_project:
        path: /path/to/curioshelf-project
  - do:
      ensure_scene3d_kinds: {}
  - do:
      create_material:
        entity_id: mat-steel
        texture_entity_id: tex-steel
        shine: 0.35
  - do:
      render_preview:
        entity_id: mat-steel
        size: 128
```

Run:

```bash
python -m curioshelf.host.script path/to/script.yaml --project /path/to/project
# or
from curioshelf.host import run_yaml
run_yaml("script.yaml", project_path="/path/to/project")
```

Acceptance stages under `tests/stories/suites/game_assets/stages/` use the same
`steps[].do` shape (`kind: user_story`) and are the contract for verb stability.

## Feature map (M7 / M8)

### Acquire + bind (raster)

| Verb | Role |
|------|------|
| `ingest_bytes` | Upload / handmade → bound cell |
| `produce_cell` | Text-to-image (N takes → intermediates when n>1) |
| `img2img` | Redraw from source digest/path/cell tip |
| `join_artifacts` | Compose intermediates (hstrip / concat) → tip |
| `attach_digest` / `commit_artifact` | Re-bind / low-level commit |

Bindings always include project context + `entity_id` / `state` / optional `run_id`
/ `role`. Image models are injectable profiles (`qwen-image-2512-lightning`,
`sdxl-match3`, …) selected by template `profile`.

### Scene3D (objects → pod)

| Verb | Role |
|------|------|
| `ensure_scene3d_kinds` | Register material / mesh / textured_mesh / compound |
| `create_material` | Texture binding + shading params |
| `create_mesh` | Geometry + UV material slots |
| `create_textured_mesh` | Mesh + slot→material map |
| `create_compound` | Group objects with transforms (pod assembly) |
| `render_preview` | Preview any of the above → bound `preview` tip |

```text
texture → material → mesh → textured_mesh → compound(pod)
                         ↘ render_preview → raster tip
```

## Install from a host repo

```bash
pip install -e /path/to/curioshelf[web]
# then import curioshelf.host
```

CurioShelf does not import host packages. Hosts depend on CurioShelf only.

## Repairs: objects, variants and links

An *object* is one entity whose looks are *variants* (cells named `<variant>.<view>`, extras under
`metadata.variants.<variant>`). When data was imported as separate entities per look, or grouped wrongly, these verbs
reshape the catalogue. They run through `/studio/do` (also on a hosted server), take `dry_run: true` to preview, and every
committed one is a change set (`kind: web-ui`, the server-stamped principal, `origin` you supply or `studio`).

| Verb | Params | Effect |
|---|---|---|
| `merge_into_object` | `object_id`, `members: [{entity, variant}]` | Each member becomes a variant; its cells become `<variant>.<view>`, extras move under `metadata.variants`, the member is removed, links to it now point at the object. Members must be one kind and not already objects. An existing object of that id gains the variants. |
| `split_variant` | `object_id`, `variant`, `new_id?` | The reverse: the variant becomes an entity of its own. |
| `rename_variant` | `object_id`, `variant`, `to` | |
| `move_variant` | `object_id`, `variant`, `to_object`, `as_variant?` | To another object of the same kind. |
| `link_entities` / `unlink_entities` | `source`, `relation`, `target?` | Named link in `metadata.links`. |

In the web UI: tick entities in a list and choose **Group into object…**; an object's variants offer **Split out / Rename /
Move**; an entity has **Add link…** and **Remove**.

A producer that regroups (like Pale Blue Dot's exporter) should push with `--prune`; a manual repair is overwritten by the
next export if the producer's own rules still disagree, so fix the rules too.
