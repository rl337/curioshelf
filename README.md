# CurioShelf

Production asset manager: versioned CMS (universe SQLite + CAS) plus a visual
2D game-asset workflow (sources / slices / templates / objects) with PySide6.

## Features

### CMS (production)

- Content-addressed media (CAS) and per-universe versioned repositories
- Ops registry: ingest, refs/log/diff, edit, media-add, promote/staging, drop/gc, checkout/export
- Host projects register extension ops (FOLK: tempest `run`, lockplan, render)
- Scriptable / headless via `CmsSession` and `ApplicationInterface` CMS methods
- Product surface aims at industry CMS practice: graph-first shell with peer
  **Editorial** (video + copy) and **Interactive** (game/dialogue) pillars —
  see [PRODUCT_SURFACE_REQUIREMENTS.md](PRODUCT_SURFACE_REQUIREMENTS.md).
  Game-host pipeline (Pale Blue Dot, Boulder Roll, FOLK as one host): tracking
  [#12](https://github.com/rl337/curioshelf/issues/12), acceptance stories in
  [USER_STORIES_GAME_ASSETS.md](USER_STORIES_GAME_ASSETS.md).
  Studio actions: `StudioDesk` / `StudioHarness` (`curioshelf.studio`) — same verbs as the
  UI, assembled via `curioshelf.di`, acceptance via `tests/test_studio_acceptance.py`
  (STU-*) and MechaHarness-shaped YAML stages under `tests/stories/suites/` (**M1–M8**).
  **Host access:** other projects call the action layer via Python
  (`curioshelf.host.HeadlessClient` / `PaleBlueDotClient`) or YAML
  (`curioshelf.host.run_yaml` / `python -m curioshelf.host.script`) — see
  [HOST_ACTION_LAYER.md](HOST_ACTION_LAYER.md).
  Product tools: `curioshelf.tools` (`sprites.*`, host plugins) via `run_tool` /
  `/api/v1/tools`. Host packages (FOLK, PBD, …) register their own namespaces —
  CurioShelf does not import FOLK. FOLK pipelines use
  `from folk.asset_ops import run_asset_op, judge_text` which registers `folk.*`.
  Coverage: `pytest tests/test_studio_acceptance.py tests/stories --cov=curioshelf`.
  CI (GitHub Actions): ruff lint/format on GA/Studio gate paths, then
  `pytest -m "not qt and not display"` (no PySide6/svglib/FOLK required).

### Import format

Hosts bring data in as a stream of YAML documents (one record each, like LDIF for LDAP):
`python -m curioshelf.importfmt import|check|export`. Spec: [IMPORT_FORMAT.md](IMPORT_FORMAT.md).

### Host action layer (M7 / M8)

- **Acquire + bind:** `ingest_bytes`, `produce_cell` (txt2img), `img2img`,
  `join_artifacts`, `commit_artifact` — bytes in, cell binding out; injectable
  image-model profiles (Qwen, SDXL/checkpoint, …).
- **Scene3D:** `material` → `mesh` → `textured_mesh` → `compound` (pod assembly)
  with `render_preview` at every level.
- Drive from host repos with code or YAML (not a forked Comfy client).

### Game asset mode

- Import and tag large SVG or raster source files
- **View-based slice creation** with 1:1 correspondence between views and slices
- Group slices under named objects with multiple layers (concept, working, production)
- Template system for defining required views/states
- Visual feedback on object completeness
- Clean JSON metadata storage
- Export functionality for sprite frames and spritesheets

### Project modes

`curioshelf.json` `mode`: `game` (default), `cms`, or `both` (game dirs + `c23s/` + `media/cas/`).

## What's New in V2

- **Simplified Sources Tab**: Focused purely on source image management
- **Enhanced Objects Tab**: Integrated slice creation for object views
- **1:1 Correspondence**: Each object view has exactly one corresponding slice
- **Better UX**: Single workflow for object completion
- **Improved Architecture**: Clean separation between UI and business logic

## Installation

1. Install Python 3.9 or higher
2. Install Poetry: https://python-poetry.org/docs/#installation
3. Install dependencies:
   ```bash
   poetry install
   # Web UI (recommended):
   poetry install -E web
   # Optional Qt desktop UI:
   poetry install -E gui
   ```

   Or with pip from a host venv:
   ```bash
   pip install -e '.[web]'
   ```

## Usage

### Host scripting (code or YAML)

```bash
# YAML pipeline (same verbs as Studio / stories)
python -m curioshelf.host.script samples/host_script_example.yaml --project /path/to/project
```

```python
from curioshelf.host import PaleBlueDotClient, run_yaml

client = PaleBlueDotClient(project_path="/path/to/project")
client.render_preview(entity_id="pod-cabin-props")
run_yaml("pipeline.yaml", project_path="/path/to/project")
```

Full verb map: [HOST_ACTION_LAYER.md](HOST_ACTION_LAYER.md).  
Acceptance stories: [USER_STORIES_GAME_ASSETS.md](USER_STORIES_GAME_ASSETS.md).

### Web UI (REST + JS)

Instrumentable browser UI and OpenAPI surface (agents use the same `/api/v1/*` routes):

```bash
curioshelf-web --port 8787
# or
python -m curioshelf.web.server --port 8787
```

Open http://127.0.0.1:8787/ — tabs mirror the desktop app (Project, Sources, Templates, Objects) plus **CMS** (universe open / ls / show / execute op). Docs: http://127.0.0.1:8787/docs

### Desktop (optional Qt)

```bash
poetry run curioshelf --run-for-real --ui qt
```

### Basic Workflow (V2)

1. **Sources Tab**: Import and manage source images (simplified)
2. **Templates Tab**: Create and manage templates with visual representation of required views
3. **Objects Tab**: Create objects, assign templates, and create slices for views (enhanced)

#### Detailed Steps:
1. **Import Source**: In Sources tab, click "Import Source" to load an image file
2. **Create Template**: In Templates tab, create templates with required views (e.g., "front", "back", "walk1")
3. **Create Object**: In Objects tab, create objects and assign templates
4. **Create Slices**: In Objects tab, select a source, select a view, draw selection, and create slice
5. **Track Progress**: View template compliance with visual progress bars and status indicators

#### V2 Improvements:
- **Unified Workflow**: Slice creation is now part of the object management process
- **1:1 Correspondence**: Each view has exactly one corresponding slice
- **Better Organization**: No orphaned slices or duplicate views
- **Clearer Mental Model**: Views and slices are directly connected

### Templates

Templates define the required views for different types of objects:
- **Character**: front, back, left, right, walk1, walk2, idle
- **Tile**: base, variant1, variant2
- **UI Element**: normal, hover, pressed, disabled

## Project Structure

```
curioshelf/
├── curioshelf/          # Core Python module
│   ├── __init__.py
│   └── models.py        # Data models
├── gui/                 # Qt GUI code
│   ├── __init__.py
│   ├── tabbed_main_window.py # Main tabbed application window
│   ├── sources_tab.py   # Sources management tab
│   ├── templates_tab.py # Templates management tab
│   ├── objects_tab.py   # Objects management tab
│   ├── main_window.py   # Legacy main window (deprecated)
│   ├── canvas_widget.py # Image canvas and selection
│   ├── object_panel.py  # Legacy object panel (deprecated)
│   └── template_panel.py # Legacy template panel (deprecated)
├── assets/              # Test images and example SVGs
├── metadata/            # Object and template definitions
├── build/               # Output files (excluded from git)
├── main.py              # Application entry point
├── test_app.py          # Test suite
├── run.sh               # Launcher script
└── pyproject.toml       # Poetry configuration
```

## Development

This is a work in progress. Current features:
- ✅ Modern tabbed interface with dedicated views
- ✅ Sources tab for image import and slice creation
- ✅ Templates tab with visual template cards
- ✅ Objects tab with compliance tracking
- ✅ Core data models with JSON persistence
- ✅ PySide6 GUI framework
- ✅ Image loading and rectangular region selection
- ✅ Template compliance with progress indicators
- ✅ Cross-tab communication and real-time updates

Planned features:
- 🔄 Image slicing and export
- 🔄 SVG support
- 🔄 Filters (pixelation, palettization)
- 🔄 Spritesheet generation
- 🔄 Batch operations
