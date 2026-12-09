"""Repairs: facets into objects, objects back into facets, link and unlink."""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from curioshelf.kinds import repair as R
from curioshelf.project_kinds import KindEntity, ProjectKinds, read_project_kinds

pytestmark = pytest.mark.timeout(60)


def _cell(n: str) -> dict:
    return {"sha256": n * 64, "measurement": {"width": 4}, "changeset": "cs-old"}


def _kinds() -> ProjectKinds:
    k = ProjectKinds()
    k.register_templates({"door": {"id": "door", "label": "Door", "required_states": ["vector"]},
                          "gem": {"id": "gem", "label": "Gem", "required_states": []}})
    k.entities["door-open"] = KindEntity("door-open", "door", "door-open", "final", {"category": "scene", "notes": "wide"}, {"vector": _cell("1")})
    k.entities["door-closed"] = KindEntity("door-closed", "door", "door-closed", "placeholder", {"category": "scene"}, {"vector": _cell("2")})
    k.entities["gem-1"] = KindEntity("gem-1", "gem", "gem-1", "final", {"links": {"next": "door-open"}}, {})
    k.entities["gem-2"] = KindEntity("gem-2", "gem", "gem-2", "final", {}, {})
    return k


MEMBERS = [{"entity": "door-open", "variant": "open"}, {"entity": "door-closed", "variant": "closed"}]


def _merged() -> ProjectKinds:
    k = _kinds()
    R.merge_into_object(k, object_id="door", members=MEMBERS, changeset="cs-new")
    return k


def test_merge_makes_one_object_with_variant_cells_and_keeps_what_belonged_to_each_look():
    k = _merged()
    door = k.entities["door"]
    assert set(k.entities) == {"door", "gem-1", "gem-2"}
    assert {s for s, c in door.states.items() if c} == {"open.vector", "closed.vector"}
    assert door.states["open.vector"]["sha256"] == "1" * 64 and door.states["open.vector"]["changeset"] == "cs-new"
    assert door.status == "placeholder"                                  # as finished as its weakest look
    assert door.metadata["variants"] == {"open": {"notes": "wide"}} and door.metadata["category"] == "scene"
    assert door.is_complete(k.templates["door"])
    assert k.entities["gem-1"].metadata["links"] == {"next": "door"}     # links to a merged-away entity follow it


def test_merge_into_an_existing_object_adds_variants_and_rejects_bad_input():
    k = _merged()
    k.entities["door-locked"] = KindEntity("door-locked", "door", "door-locked", "final", {}, {"vector": _cell("3")})
    R.merge_into_object(k, object_id="door", members=[{"entity": "door-locked", "variant": "locked"}])
    assert k.entities["door"].variants() == ["closed", "locked", "open"] and "door-locked" not in k.entities
    for bad in (
        dict(object_id="x", members=[]),
        dict(object_id="x", members=[{"entity": "nope", "variant": "a"}]),
        dict(object_id="x", members=[{"entity": "gem-1", "variant": "a"}, {"entity": "gem-2", "variant": "a"}]),
        dict(object_id="x", members=[{"entity": "gem-1", "variant": "a.b"}]),
        dict(object_id="x", members=[{"entity": "gem-1", "variant": "a"}, {"entity": "door", "variant": "b"}]),  # mixed kinds
        dict(object_id="x", members=[{"entity": "door", "variant": "a"}]),                                       # already an object
    ):
        before = set(k.entities)
        with pytest.raises(R.RepairError):
            R.merge_into_object(k, **bad)
        assert set(k.entities) == before


def test_split_is_the_reverse_of_merge():
    k = _merged()
    R.split_variant(k, object_id="door", variant="open", new_id="door-open")
    back = k.entities["door-open"]
    assert back.states["vector"]["sha256"] == "1" * 64 and back.metadata["notes"] == "wide"
    assert k.entities["door"].variants() == ["closed"] and "variants" not in k.entities["door"].metadata
    with pytest.raises(R.RepairError):
        R.split_variant(k, object_id="door", variant="open")          # already gone
    with pytest.raises(R.RepairError):
        R.split_variant(k, object_id="door", variant="closed", new_id="gem-1")  # id taken


def test_rename_and_move_variant():
    k = _merged()
    R.rename_variant(k, object_id="door", variant="open", to="ajar")
    assert k.entities["door"].variants() == ["ajar", "closed"] and k.entities["door"].metadata["variants"] == {"ajar": {"notes": "wide"}}
    with pytest.raises(R.RepairError):
        R.rename_variant(k, object_id="door", variant="ajar", to="closed")
    k.entities["hatch"] = KindEntity("hatch", "door", "hatch", "final", {}, {"vector": None})
    R.move_variant(k, object_id="door", variant="ajar", to_object="hatch", as_variant="open")
    assert k.entities["hatch"].variants() == ["open"] and k.entities["door"].variants() == ["closed"]
    assert k.entities["hatch"].metadata["variants"] == {"open": {"notes": "wide"}}
    with pytest.raises(R.RepairError):
        R.move_variant(k, object_id="door", variant="closed", to_object="gem-1")     # different kind


def test_link_and_unlink():
    k = _kinds()
    R.link(k, source="gem-2", relation="next", target="gem-1")
    assert k.entities["gem-2"].metadata["links"] == {"next": "gem-1"}
    assert R.link(k, source="gem-2", relation="next", target="gem-1").counts["entity"]["unchanged"] == 1
    R.unlink(k, source="gem-2", relation="next")
    assert "links" not in k.entities["gem-2"].metadata
    for call in (lambda: R.unlink(k, source="gem-2", relation="next"), lambda: R.link(k, source="gem-2", relation="n", target="zz")):
        with pytest.raises(R.RepairError):
            call()


def test_a_repair_runs_on_a_copy_and_leaves_the_original_alone():
    k = _kinds()
    work, out = R.apply_operation(k, "merge_into_object", {"object_id": "door", "members": MEMBERS}, None)
    assert "door" in work.entities and "door" not in k.entities and out.counts["entity"]["deleted"] == 2


# --- through a hosted server: dry run, commit, change set, principal, persistence -------------------------------------

def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("rep") / "proj"
    port = _port()
    proc = subprocess.Popen([sys.executable, "-m", "curioshelf.web.server", "--project", str(root), "--create", "--auth", "none", "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}/api/v1"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/health", timeout=1).read()
            break
        except Exception:
            time.sleep(0.1)
    yield url, root
    proc.terminate()
    proc.wait(10)


def _call(url, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    h = {"Content-Type": "application/json"} if isinstance(body, (dict, list)) else {}
    req = urllib.request.Request(url, data=data, method=method, headers={**h, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def test_repair_over_the_api(server):
    url, root = server
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2"><path d="M0 0h2v2z"/></svg>'
    dg = hashlib.sha256(svg).hexdigest()
    assert _call(f"{url}/blobs/{dg}", "PUT", svg, {"Content-Type": "application/octet-stream"})[0] == 200
    stream = "spec: curioshelf-import/1\n---\nrecord: kind\nid: door\nstates: [vector]\n"
    for n in ("robin-idle", "robin-walk-1"):
        stream += f"---\nrecord: entity\nid: {n}\nkind: door\n---\nrecord: cell\nentity: {n}\nstate: vector\ndigest: sha256:{dg}\n"
    assert _call(f"{url}/import?origin=t", "POST", stream.encode(), {"Content-Type": "application/yaml"})[0] == 200
    do = lambda verb, **p: _call(f"{url}/studio/do", "POST", {"verb": verb, "params": p})  # noqa: E731
    members = [{"entity": "robin-idle", "variant": "idle"}, {"entity": "robin-walk-1", "variant": "walk-1"}]

    code, dry = do("merge_into_object", object_id="robin", members=members, dry_run=True)
    assert code == 200 and dry["dry_run"] and dry["changeset"] is None and dry["counts"]["entity"]["deleted"] == 2
    assert {e["id"] for e in _call(f"{url}/catalogue")[1]["entities"]} == {"robin-idle", "robin-walk-1"}   # nothing changed

    code, done = do("merge_into_object", object_id="robin", members=members, principal="someone-else", origin="repair")
    assert code == 200 and done["changeset"]
    assert {e["id"] for e in _call(f"{url}/catalogue")[1]["entities"]} == {"robin"}
    log = _call(f"{url}/changesets")[1]["changesets"][0]
    assert log["id"] == done["changeset"] and log["origin"] == "repair" and log["kind"] == "web-ui"
    assert log["principal"] is None                    # the client cannot name itself; the server stamps who authenticated
    saved = read_project_kinds(root).entities["robin"]                     # persisted, not just in memory
    assert saved.variants() == ["idle", "walk-1"]

    code, bad = do("merge_into_object", object_id="robin", members=[{"entity": "ghost", "variant": "x"}])
    assert code == 400 and "ghost" in json.dumps(bad)
    assert do("split_variant", object_id="robin", variant="idle", new_id="robin-idle")[0] == 200
