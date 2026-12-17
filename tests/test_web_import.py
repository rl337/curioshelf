"""Network import/export and blobs on the real FastAPI app, session and desk (IMPORT_FORMAT.md)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from curioshelf.project_kinds import read_project_kinds
from curioshelf.web.app import create_app
from curioshelf.web.session import reset_session

PNG_A, PNG_B = b"\x89PNG-a", b"\x89PNG-b"
DIG_A, DIG_B = hashlib.sha256(PNG_A).hexdigest(), hashlib.sha256(PNG_B).hexdigest()
HEADER = "---\nspec: curioshelf-import/1\n"
KIND = "---\nrecord: kind\nid: piece\nstates: [still, idle]\n"
ENTITY = "---\nrecord: entity\nid: plate\nkind: piece\nstatus: rendered\n"


def cell(state: str, ref: str) -> str:
    return f"---\nrecord: cell\nentity: plate\nstate: {state}\n{ref}\n"


@pytest.fixture()
def server(tmp_path: Path):
    session = reset_session()
    session.default_projects_root = tmp_path / "projects"
    client = TestClient(create_app())
    root = tmp_path / "proj"
    assert (
        client.post(
            "/api/v1/project/create", json={"name": "proj", "path": str(root)}
        ).status_code
        == 200
    )
    return client, root, session


def put(client, data: bytes):
    return client.put(f"/api/v1/blobs/{hashlib.sha256(data).hexdigest()}", content=data)


def test_blob_upload_is_verified_idempotent_and_readable(server):
    client, root, _ = server
    r = put(client, PNG_A)
    assert r.status_code == 200 and r.json() == {
        "digest": DIG_A,
        "size": len(PNG_A),
        "created": True,
    }
    assert put(client, PNG_A).json()["created"] is False
    assert client.head(f"/api/v1/blobs/{DIG_A}").status_code == 200
    assert client.get(f"/api/v1/blobs/{DIG_A}").content == PNG_A
    assert client.head(f"/api/v1/blobs/{DIG_B}").status_code == 404
    assert (root / "media" / "cas" / DIG_A[:2] / DIG_A[2:4] / DIG_A).is_file()


def test_blob_with_the_wrong_hash_or_a_bad_name_is_rejected(server):
    client, root, _ = server
    assert client.put(f"/api/v1/blobs/{DIG_B}", content=PNG_A).status_code == 400
    assert not (root / "media" / "cas" / DIG_B[:2]).exists()
    for bad in ("..%2F..%2Fetc%2Fpasswd", "abc", "G" * 64, DIG_A[:-1]):
        assert client.put(f"/api/v1/blobs/{bad}", content=b"x").status_code in (
            400,
            404,
            422,
        ), bad


def test_missing_lists_only_what_is_not_stored(server):
    client, *_ = server
    put(client, PNG_A)
    r = client.post("/api/v1/blobs/missing", json={"digests": [DIG_A, DIG_B, DIG_B]})
    assert r.json() == {"missing": [DIG_B], "checked": 2}
    assert client.post("/api/v1/blobs/missing", json={"nope": 1}).status_code == 400


def test_import_is_visible_to_the_desk_and_survives_the_desks_own_saves(server):
    client, root, session = server
    put(client, PNG_A)
    text = HEADER + KIND + ENTITY + cell("still", f"digest: sha256:{DIG_A}")
    r = client.post("/api/v1/import", content=text)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] and r.json()["counts"]["cell"]["created"] == 1
    kinds = session.desk.state.project_kinds
    assert (
        kinds.entities["plate"].states["still"]["sha256"] == DIG_A
    )  # the live state, not just the files
    assert read_project_kinds(root).entities["plate"].states["still"]["sha256"] == DIG_A
    # the desk later saves its own state (declaring another kind): the import must still be there
    declared = session.desk.declare_kinds(
        kinds={
            "kinds": {"extra": {"id": "extra", "label": "Extra", "required_states": []}}
        }
    )
    assert declared["ok"], declared
    after = read_project_kinds(root)
    assert "plate" in after.entities and "extra" in after.templates  # both survive
    assert (
        client.post("/api/v1/import", content=text).json()["counts"]["cell"][
            "unchanged"
        ]
        == 1
    )


def test_a_bad_stream_is_422_with_the_full_report_and_changes_nothing(server):
    client, _, session = server
    text = (
        HEADER
        + KIND
        + ENTITY
        + cell("still", f"digest: {DIG_A}")
        + cell("idle", f"digest: {DIG_B}")
    )
    r = client.post("/api/v1/import", content=text)
    body = r.json()
    assert r.status_code == 422 and not body["ok"] and not body["committed"]
    assert {m["digest"] for m in body["missing_digests"]} == {DIG_A, DIG_B}
    assert "plate" not in session.desk.state.project_kinds.entities
    ok = client.post("/api/v1/import?continue_on_error=true", content=text)
    assert (
        ok.status_code == 422 and ok.json()["committed"]
    )  # applied what it could, still says it was not clean


def test_dry_run_checks_without_writing(server):
    client, _, session = server
    put(client, PNG_A)
    r = client.post(
        "/api/v1/import?dry_run=true",
        content=HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}"),
    )
    assert r.status_code == 200 and r.json()["dry_run"] and not r.json()["committed"]
    assert session.desk.state.project_kinds.entities == {}


def test_file_references_cannot_make_the_server_read_its_own_files(server, tmp_path):
    client, root, _ = server
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"not for you")
    for ref in (f"file: {secret}", "file: ../secret.txt"):
        r = client.post(
            "/api/v1/import", content=HEADER + KIND + ENTITY + cell("still", ref)
        )
        assert r.status_code == 422 and "not accepted here" in r.text
    assert not (root / "media" / "cas").exists() or not any(
        (root / "media" / "cas").rglob("*")
    )


def test_export_round_trips_through_the_api(server, tmp_path):
    client, *_ = server
    put(client, PNG_A)
    client.post(
        "/api/v1/import",
        content=HEADER + KIND + ENTITY + cell("still", f"digest: {DIG_A}"),
    )
    dump = client.get("/api/v1/export")
    assert dump.status_code == 200 and dump.headers["content-type"].startswith(
        "text/yaml"
    )
    # a second, empty server given the same blobs and the dump ends up with the same dump
    session2 = reset_session()
    session2.default_projects_root = tmp_path / "p2"
    other = TestClient(create_app())
    root2 = tmp_path / "other"
    other.post("/api/v1/project/create", json={"name": "other", "path": str(root2)})
    put(other, PNG_A)
    assert other.post("/api/v1/import", content=dump.text).status_code == 200
    assert other.get("/api/v1/export").text == dump.text


def test_it_needs_an_open_project_and_limits_body_sizes(tmp_path, monkeypatch):
    reset_session()
    client = TestClient(create_app())
    assert client.post("/api/v1/import", content=HEADER).status_code == 409
    assert client.get("/api/v1/export").status_code == 409
    from curioshelf.web import import_routes

    session = reset_session()
    session.default_projects_root = tmp_path
    client = TestClient(create_app())
    client.post(
        "/api/v1/project/create", json={"name": "p", "path": str(tmp_path / "p")}
    )
    monkeypatch.setattr(import_routes, "MAX_STREAM", 10)
    assert client.post("/api/v1/import", content=HEADER + KIND).status_code == 413
    monkeypatch.setattr(import_routes, "MAX_BLOB", 3)
    assert put(client, PNG_A).status_code == 413


def test_a_caf_blob_is_typed_and_comes_back_as_wav_on_request(server):
    import struct

    client, _, _ = server
    desc = struct.pack(">d4sIIIII", 8000, b"lpcm", 2, 2, 1, 1, 16)
    pcm = struct.pack("<4h", 0, 100, -100, 5)
    caf = (b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", 32) + desc
           + b"data" + struct.pack(">q", len(pcm) + 4) + b"\0\0\0\0" + pcm)
    assert put(client, caf).status_code == 200
    digest = hashlib.sha256(caf).hexdigest()
    raw = client.get(f"/api/v1/blobs/{digest}")
    assert raw.headers["content-type"].startswith("audio/x-caf") and raw.content == caf
    wav = client.get(f"/api/v1/blobs/{digest}?as=wav")
    assert wav.headers["content-type"].startswith("audio/wav") and wav.content[:4] == b"RIFF" and wav.content.endswith(pcm)
    assert client.get(f"/api/v1/blobs/{hashlib.sha256(PNG_A).hexdigest()}?as=wav").status_code == 404
