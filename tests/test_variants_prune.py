"""Objects with variants (<variant>.<view> cells) and import --prune."""

from __future__ import annotations

from curioshelf.importfmt import import_stream
from curioshelf.project_kinds import read_project_kinds

D1 = "sha256:" + "1" * 64
D2 = "sha256:" + "2" * 64


def _stream(entities: dict[str, list[str]]) -> str:
    out = ["spec: curioshelf-import/1\n---\nrecord: kind\nid: door\nstates: [vector]\n"]
    for eid, states in entities.items():
        out.append(f"---\nrecord: entity\nid: {eid}\nkind: door\n")
        for st in states:
            out.append(f"---\nrecord: cell\nentity: {eid}\nstate: {st}\ndigest: {D1}\n")
    return "".join(out)


def _run(tmp_path, text, **kw):
    import hashlib

    from curioshelf.importfmt import apply as A  # noqa: PLC0415

    cas = A.FilesystemCas(tmp_path / "media" / "cas")
    cas.root.mkdir(parents=True, exist_ok=True)
    d = cas.put(b"x")
    text = text.replace(D1, f"sha256:{d if isinstance(d, str) else hashlib.sha256(b'x').hexdigest()}")
    return import_stream(text, project_root=tmp_path, **kw)


def test_variants_complete_only_when_every_variant_has_every_view(tmp_path):
    r = _run(tmp_path, _stream({"door": ["open.vector", "closed.vector"]}))
    assert r.ok, r.errors
    kinds = read_project_kinds(tmp_path)
    ent, tpl = kinds.entities["door"], kinds.templates["door"]
    assert ent.variants() == ["closed", "open"] and ent.is_complete(tpl)

    ent.states["locked.still"] = {"sha256": "ab"}  # a third variant without the required view
    assert ent.missing_states(tpl) == ["locked.vector"]


def test_plain_entities_are_unchanged(tmp_path):
    assert _run(tmp_path, _stream({"door": ["vector"]})).ok
    kinds = read_project_kinds(tmp_path)
    assert kinds.entities["door"].variants() == [] and kinds.entities["door"].is_complete(kinds.templates["door"])


def test_prune_retires_what_the_stream_no_longer_names(tmp_path):
    assert _run(tmp_path, _stream({"door-open": ["vector"], "door-closed": ["vector"], "gate": ["vector"]})).ok
    # regroup: one object `door` with variants; `gate` is still named but loses nothing; the old halves go
    text = _stream({"door": ["open.vector", "closed.vector"], "gate": ["vector"]})

    plain = _run(tmp_path, text)
    assert plain.ok and set(read_project_kinds(tmp_path).entities) == {"door-open", "door-closed", "gate", "door"}

    pruned = _run(tmp_path, text, prune=True)
    assert pruned.ok, pruned.errors
    assert set(read_project_kinds(tmp_path).entities) == {"door", "gate"}
    assert pruned.counts["entity"]["deleted"] == 2


def test_prune_drops_cells_the_stream_no_longer_names(tmp_path):
    assert _run(tmp_path, _stream({"door": ["vector", "open.vector"]})).ok
    assert _run(tmp_path, _stream({"door": ["open.vector"]}), prune=True).ok
    assert list(read_project_kinds(tmp_path).entities["door"].states) == ["open.vector"]


def test_prune_only_touches_kinds_the_stream_mentions(tmp_path):
    other = "spec: curioshelf-import/1\n---\nrecord: kind\nid: other\nstates: []\n---\nrecord: entity\nid: keep\nkind: other\n"
    assert import_stream(other, project_root=tmp_path).ok
    assert _run(tmp_path, _stream({"door": ["vector"]}), prune=True).ok
    assert "keep" in read_project_kinds(tmp_path).entities
