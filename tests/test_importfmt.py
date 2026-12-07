"""curioshelf-import/1: parse, validate, apply, export (IMPORT_FORMAT.md)."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from curioshelf.importfmt import export_project, import_stream, parse_stream
from curioshelf.importfmt.__main__ import main as cli
from curioshelf.project_kinds import read_project_kinds

PNG_A = b"\x89PNG-a"
PNG_B = b"\x89PNG-b"
DIG_A = hashlib.sha256(PNG_A).hexdigest()
DIG_B = hashlib.sha256(PNG_B).hexdigest()

HEADER = "---\nspec: curioshelf-import/1\nstatus_ladder: [placeholder, intermediate, rendered, final]\n"
KIND = "---\nrecord: kind\nid: piece\nlabel: Piece\nstates: [still, {name: idle, media: {frames: 8}}]\n"
ENTITY = "---\nrecord: entity\nid: plate\nkind: piece\nstatus: rendered\nlinks: {next: bolt}\ntier: 2\n"


def cell(state: str, ref: str) -> str:
    return f"---\nrecord: cell\nentity: plate\nstate: {state}\n{ref}\n"


@pytest.fixture
def proj(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    return root


def put_blob(root: Path, data: bytes) -> str:
    d = hashlib.sha256(data).hexdigest()
    p = root / "media" / "cas" / d[:2] / d[2:4] / d
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return d


def test_digest_import_is_idempotent(proj):
    put_blob(proj, PNG_A)
    text = (
        HEADER
        + KIND
        + ENTITY
        + cell("still", f"digest: sha256:{DIG_A}\nmedia: {{width: 64}}")
    )
    first = import_stream(text, project_root=proj)
    assert first.ok and first.committed
    assert first.counts["cell"]["created"] == 1
    second = import_stream(text, project_root=proj)
    assert second.ok
    assert all(c["created"] == c["updated"] == 0 for c in second.counts.values())
    ent = read_project_kinds(proj).entities["plate"]
    assert ent.states["still"]["sha256"] == DIG_A
    assert ent.states["still"]["measurement"] == {"width": 64}
    assert ent.metadata == {"tier": 2, "links": {"next": "bolt"}}
    assert ent.states["idle"] is None


def test_record_order_does_not_matter(proj):
    put_blob(proj, PNG_A)
    text = HEADER + cell("still", f"digest: {DIG_A}") + ENTITY + KIND
    assert import_stream(text, project_root=proj).ok


def test_missing_blobs_are_all_reported_and_nothing_is_written(proj):
    text = (
        HEADER
        + KIND
        + ENTITY
        + cell("still", f"digest: {DIG_A}")
        + cell("idle", f"digest: {DIG_B}")
    )
    r = import_stream(text, project_root=proj)
    assert not r.ok and not r.committed
    assert {m["digest"] for m in r.missing_digests} == {DIG_A, DIG_B}
    assert not (proj / "curioshelf.json").exists()


def test_file_reference_ingests_and_checks_sha(proj, tmp_path):
    pkg = tmp_path / "pkg"
    (pkg / "img").mkdir(parents=True)
    (pkg / "img" / "a.png").write_bytes(PNG_A)
    ok = HEADER + KIND + ENTITY + cell("still", f"file: img/a.png\nsha256: {DIG_A}")
    r = import_stream(ok, project_root=proj, base_dir=pkg)
    assert r.ok and (proj / "media/cas" / DIG_A[:2] / DIG_A[2:4] / DIG_A).is_file()
    bad = (
        HEADER + KIND + ENTITY + cell("still", f"file: img/a.png\nsha256: '{'0' * 64}'")
    )
    r2 = import_stream(bad, project_root=tmp_path / "other", base_dir=pkg)
    assert not r2.ok and "mismatch" in str(r2.errors[0])


def test_validation_errors_name_document_and_key(proj):
    text = (
        HEADER
        + KIND
        + "---\nrecord: entity\nid: x\nkind: nope\n"
        + "---\nrecord: cell\nentity: ghost\nstate: still\ndigest: sha256:abc\n"
        + "---\nrecord: widget\nid: y\n"
    )
    r = import_stream(text, project_root=proj)
    msgs = [str(e) for e in r.errors]
    assert not r.ok
    assert any("document 4" in m and "record must be one of" in m for m in msgs)
    assert any("digest must be sha256" in m for m in msgs)
    assert any("unknown kind 'nope'" in m for m in msgs)


def test_unquoted_numeric_digest_is_rejected_with_a_hint(proj):
    text = HEADER + KIND + ENTITY + cell("still", f"digest: {'1' * 64}")
    r = import_stream(text, project_root=proj)
    assert not r.ok and "quote" in str(r.errors[0])


def test_bad_header_and_empty_stream(proj):
    assert not import_stream("---\nrecord: kind\nid: a\n", project_root=proj).ok
    assert not import_stream("", project_root=proj).ok
    assert not import_stream(
        "spec: curioshelf-import/1\n---\n[unclosed", project_root=proj
    ).ok


def test_status_must_be_on_the_ladder(proj):
    r = import_stream(
        HEADER + KIND + ENTITY.replace("rendered", "shiny"), project_root=proj
    )
    assert not r.ok and "ladder" in str(r.errors[0])


def test_unsupported_role_is_an_error_not_silently_a_tip(proj):
    r = import_stream(
        HEADER + KIND + ENTITY + cell("still", f"role: candidate\ndigest: {DIG_A}"),
        project_root=proj,
    )
    assert not r.ok and "role" in str(r.errors[0])


def test_dry_run_and_check_write_nothing(proj):
    put_blob(proj, PNG_A)
    text = HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}")
    r = import_stream(text, project_root=proj, dry_run=True)
    assert r.ok and not r.committed and not (proj / "curioshelf.json").exists()


def test_continue_on_error_applies_the_valid_records(proj):
    put_blob(proj, PNG_A)
    text = (
        HEADER
        + KIND
        + ENTITY
        + cell("still", f"digest: {DIG_A}")
        + cell("idle", f"digest: {DIG_B}")
    )
    r = import_stream(text, project_root=proj, continue_on_error=True)
    assert not r.ok and r.committed
    ent = read_project_kinds(proj).entities["plate"]
    assert ent.states["still"] and ent.states["idle"] is None


def test_put_keeps_cells_and_delete_removes_things(proj):
    put_blob(proj, PNG_A)
    base = HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}")
    assert import_stream(base, project_root=proj).ok
    renamed = HEADER + ENTITY.replace("id: plate", "id: plate\nname: Plate")
    assert import_stream(renamed, project_root=proj).ok
    ent = read_project_kinds(proj).entities["plate"]
    assert ent.name == "Plate" and ent.states["still"]["sha256"] == DIG_A

    drop_kind = HEADER + "---\nrecord: kind\nid: piece\nop: delete\n"
    r = import_stream(drop_kind, project_root=proj)
    assert not r.ok and "used by entities" in str(r.errors[0])
    gone = (
        HEADER
        + "---\nrecord: cell\nop: delete\nentity: plate\nstate: still\n"
        + "---\nrecord: entity\nop: delete\nid: plate\n"
        + drop_kind[len(HEADER) :]
    )
    assert import_stream(gone, project_root=proj).ok
    k = read_project_kinds(proj)
    assert "plate" not in k.entities and "piece" not in k.templates


def test_streams_concatenate(proj):
    """cat a b | import: a second header document is not a record and is rejected clearly."""
    put_blob(proj, PNG_A)
    r = import_stream(HEADER + KIND + HEADER + ENTITY, project_root=proj)
    assert not r.ok  # headers belong at the start only


def test_export_roundtrip_through_rsync_of_blobs(proj, tmp_path):
    """Local instance -> export -> rsync blobs -> import remotely -> identical export."""
    put_blob(proj, PNG_A)
    put_blob(proj, PNG_B)
    text = (
        HEADER
        + KIND
        + ENTITY
        + cell("still", f"digest: {DIG_A}\nmedia: {{width: 64, height: 64}}")
        + cell("idle", f"digest: {DIG_B}\nprovenance: {{tool: qwen, seed: 7}}\nfps: 6")
    )
    assert import_stream(text, project_root=proj).ok
    dump1 = export_project(proj)

    remote = tmp_path / "remote"
    shutil.copytree(
        proj / "media", remote / "media", ignore=shutil.ignore_patterns("*.meta.json")
    )
    r = import_stream(dump1, project_root=remote)
    assert r.ok, r.as_dict()
    assert export_project(remote) == dump1  # byte-identical
    assert import_stream(dump1, project_root=remote).counts["cell"]["unchanged"] == 2


def test_export_is_deterministic_and_parses(proj):
    put_blob(proj, PNG_A)
    import_stream(
        HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}"), project_root=proj
    )
    out = export_project(proj)
    assert out == export_project(proj)
    s = parse_stream(out)
    assert not s.errors and [r.type for r in s.records] == ["kind", "entity", "cell"]


def test_cli_check_import_export(proj, tmp_path, capsys):
    put_blob(proj, PNG_A)
    f = tmp_path / "in.yaml"
    f.write_text(HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}"))
    assert cli(["check", str(f), "--project", str(proj)]) == 0
    assert not (proj / "curioshelf.json").exists()
    assert cli(["import", str(f), "--project", str(proj)]) == 0
    capsys.readouterr()
    assert cli(["export", "--project", str(proj)]) == 0
    assert "record: cell" in capsys.readouterr().out
    f.write_text(HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_B}"))
    assert cli(["check", str(f), "--project", str(proj)]) == 1


def test_file_references_can_be_refused_for_network_callers(proj, tmp_path):
    (tmp_path / "secret.png").write_bytes(PNG_A)
    text = HEADER + KIND + ENTITY + cell("still", "file: secret.png")
    r = import_stream(text, project_root=proj, base_dir=tmp_path, allow_files=False)
    assert not r.ok and "not accepted here" in str(r.errors[0])
    assert not (proj / "media").exists()  # nothing was read or ingested
    assert import_stream(
        text, project_root=proj, base_dir=tmp_path
    ).ok  # local use is unchanged


def test_import_into_a_servers_in_memory_kinds_leaves_the_files_to_the_callers_save(
    proj,
):
    from curioshelf.project_kinds import ProjectKinds

    put_blob(proj, PNG_A)
    live = ProjectKinds()
    adopted = []
    text = HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}")
    r = import_stream(text, project_root=proj, kinds=live, save=adopted.append)
    assert r.ok and r.committed
    assert live.entities == {}  # the caller's object is copied, never mutated
    assert not (proj / "curioshelf.json").exists()  # the default writer was not used
    assert adopted[0].entities["plate"].states["still"]["sha256"] == DIG_A
    # starting from the adopted state, the same stream is a no-op
    again = import_stream(
        text, project_root=proj, kinds=adopted[0], save=adopted.append
    )
    assert again.counts["entity"]["unchanged"] == 1


def test_cas_writes_leave_no_temp_files(proj):
    from curioshelf.assets.cas import FilesystemCas

    cas = FilesystemCas(proj / "media" / "cas")
    d = cas.put(PNG_A)
    cas.put(PNG_A)
    assert d == DIG_A and cas.get(d) == PNG_A
    assert not list((proj / "media").rglob("*.tmp"))
