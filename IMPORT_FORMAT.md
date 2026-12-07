# CurioShelf import format — `curioshelf-import/1`

A CurioShelf project's catalogue (kinds, entities, cells) as a **stream of YAML
documents, one record per document** — the same idea as LDIF for LDAP. It is the
one way data enters CurioShelf from a host project (Pale Blue Dot, Boulder Roll, …)
and the way it moves between CurioShelf instances.

Hosts conform to this format and own their own converters. CurioShelf contains
nothing specific to any host's file layout.

Reference implementation: `curioshelf/importfmt/` · tests: `tests/test_importfmt.py`.

```bash
python -m curioshelf.importfmt check  in.yaml --project P   # validate, write nothing
python -m curioshelf.importfmt import in.yaml --project P   # apply (all-or-nothing)
python -m curioshelf.importfmt import -c in.yaml --project P  # apply the valid records
python -m curioshelf.importfmt export --project P > out.yaml
```

## Why a stream of documents

- **Streamable and appendable.** Records are separated by `---`; add one to the end.
- **Concatenable.** `cat kinds.yaml entities.yaml cells.yaml` works if only the first
  file has the header (a second header is rejected).
- **Greppable and diffable.** Export is deterministic (sorted, fixed field order), so
  two exports of the same data are byte-identical and a diff shows what changed.
- **Metadata only.** Bytes never live in the stream. A cell points at a blob.

## Shape

```yaml
---                                   # document 0: the header (required, first)
spec: curioshelf-import/1
source: {host: pale-blue-dot, commit: 3324af7}    # optional provenance
status_ladder: [placeholder, intermediate, rendered, final]   # optional
---
record: kind
id: match3-piece
label: Match-3 piece
states: [still, {name: idle, media: {frames: 8, fps: 6}}]
---
record: entity
id: junk-scrap-plate
kind: match3-piece
name: Scrap plate
status: rendered
links: {next: junk-burnt-wire}        # entity ids this one points at
tier: 2                               # unknown fields on an entity become metadata
---
record: cell
entity: junk-scrap-plate
state: still
digest: sha256:9f2c…                  # the blob is already in the store, or
# file: img/plate.png                 # …is read from disk and ingested
media: {width: 64, height: 64}
provenance: {tool: qwen-image-2512-lightning, seed: 7}
```

### Records

| `record` | key | fields |
|---|---|---|
| `kind` | `id` | `label`, `states` (names or `{name, media}`), `metadata_keys` |
| `entity` | `id` | `kind` (required), `name`, `status`, `metadata`, `links`, any other field → metadata |
| `cell` | `entity` + `state` + `role` | exactly one of `digest` / `file`; optional `sha256`, `media`, `provenance`; any other field is kept on the cell |

Every record may carry `op: put` (default) or `op: delete`; a delete needs only the key.

### Blobs

- **`digest:`** — `sha256:<64 hex>`. The blob must already be in the target store at
  `media/cas/<ab>/<cd>/<digest>`. Validation is a file-exists check, so it is fast.
  After an `rsync` of the blob store, a metadata-only stream is enough.
- **`file:`** — a path relative to the stream's folder (or `--base`). It is read,
  hashed and ingested. If `sha256:` is also given it must match.
- **Always write the `sha256:` prefix.** A bare hex digest must be quoted, because an
  all-digit value (or digits with one `e`) is read by YAML as a number. The importer
  rejects such a value with a hint rather than guessing.
- `--verify` re-hashes every blob a `digest:` points at (slow; off by default).
- The blob store's `*.meta.json` sidecars are derived; exclude them from `rsync`.

### Semantics

1. **Order in the stream does not matter.** Deletes apply first (cells, then entities,
   then kinds), then puts (kinds, entities, cells); within a phase, in stream order.
   So a delete plus a put of the same key replaces it.
2. **`put` is idempotent.** Same key, same content → reported `unchanged`, nothing written.
   A `put` of an entity keeps the cells earlier imports bound to it; cells are their own records.
3. **All-or-nothing.** Everything is validated and applied in memory; the project is
   written only if there are no errors. `-c / --continue-on-error` applies the valid
   records anyway (like `ldapadd -c`). `check` / `--dry-run` never writes.
4. **Every problem is reported together**, each naming the document number and record key,
   including *all* missing blobs, so a half-finished `rsync` is obvious and can be re-run.
5. **Unknown fields are preserved**, not rejected: on an entity they go to `metadata`, on a
   cell they stay on the cell. Unknown fields on a `kind` are ignored with a warning.
6. **`role`** is `tip` only in `/1`. Other roles (`candidate`, `intermediate`, …) are an error,
   not silently treated as a tip. They arrive in a later spec version with generation recipes.
7. A cell may use a `state` that its kind does not list (e.g. `strip`, `vector`); listed
   states are the *required* ones used for completeness.

## Moving an instance (local → remote)

```bash
python -m curioshelf.importfmt export --project local > dump.yaml
rsync -a --exclude '*.meta.json' local/media/cas/ filer:/curioshelf/media/cas/
scp dump.yaml filer: && ssh filer 'python -m curioshelf.importfmt import dump.yaml --project /curioshelf'
```

The SQLite universe database is **not** copied: two SQLite files cannot be merged. The
metadata travels as this stream. Importing an export into an empty project and exporting
again gives the same bytes (tested).

## Not in `/1`

Generation recipes (prompt, model profile, seed, how to regenerate a cell), non-`tip` roles,
version history, field-level `modify`, and a network API for import. `spec_version` exists so
these can be added without breaking existing streams.
