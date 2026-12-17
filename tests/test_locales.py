"""Locales and strings (curioshelf-import/2): records, resolver states, completeness, export, round trip."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from curioshelf.importfmt import export_project, import_stream, parse_stream
from curioshelf.importfmt.__main__ import main as cli
from curioshelf.l10n import catalogue as L
from curioshelf.project_kinds import read_project_kinds

H2 = "---\nspec: curioshelf-import/2\n"


def loc(id: str, **kw: object) -> str:
    body = "".join(f"{k}: {json.dumps(v)}\n" for k, v in kw.items())
    return f"---\nrecord: locale\nid: {id}\n{body}"


def s(key: str, locale: str, text: str, variant: str | None = None, **kw: object) -> str:
    extra = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in kw.items())
    v = f"variant: {variant}\n" if variant else ""
    return f"---\nrecord: string\nkey: {key}\n{v}locale: {locale}\ntext: {json.dumps(text, ensure_ascii=False)}\n{extra}"


BASE = (
    H2
    + loc("en", label="English", source=True, plurals=["one", "other"])
    + loc("de", label="German", fallback="en", plurals=["one", "other"])
    + loc("ru", label="Russian", fallback="en", plurals=["one", "few", "many", "other"])
    + loc("en-US-tts", label="English (US) speech", fallback="en", overlay=True)
    + s("ui.hello", "en", "Hello {name}")
    + s("items.rivet.count", "en", "{count} rivet", "one")
    + s("items.rivet.count", "en", "{count} rivets", "other")
)


@pytest.fixture
def proj(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    return root


def kinds(root: Path):
    return read_project_kinds(root)


def test_v2_records_need_a_v2_header(proj):
    text = "---\nspec: curioshelf-import/1\n" + loc("en", source=True)
    assert not import_stream(text, project_root=proj).ok
    assert any("spec: curioshelf-import/2" in str(e) for e in parse_stream(text).errors)


def test_import_stores_locales_and_strings_and_is_idempotent(proj):
    first = import_stream(BASE, project_root=proj)
    assert first.ok and first.committed
    assert first.counts["locale"]["created"] == 4 and first.counts["string"]["created"] == 3
    again = import_stream(BASE, project_root=proj)
    assert again.ok and all(c["created"] == c["updated"] == 0 for c in again.counts.values())
    k = kinds(proj)
    assert L.source_locale(k) == "en"
    assert k.strings[("ui.hello", "", "en")]["state"] == "source"


def test_locale_ids_are_normalised(proj):
    text = H2 + loc("en_us", source=True) + loc("pt_pt", fallback="en_us") + s("a", "en_US", "x") + s("a", "PT_pt", "y")
    r = import_stream(text, project_root=proj)
    assert r.ok, r.errors
    k = kinds(proj)
    assert sorted(k.locales) == ["en-US", "pt-PT"] and k.locales["pt-PT"]["fallback"] == "en-US"
    assert any("normalised" in str(w) for w in r.warnings)


def test_exactly_one_source_locale(proj):
    for text in (H2 + loc("en") + loc("de"), H2 + loc("en", source=True) + loc("de", source=True)):
        r = import_stream(text, project_root=proj)
        assert not r.ok and any("exactly one locale must be the source" in str(e) for e in r.errors)


def test_fallback_must_exist_and_not_cycle(proj):
    r = import_stream(H2 + loc("en", source=True) + loc("de", fallback="xx"), project_root=proj)
    assert any("not declared" in str(e) for e in r.errors)
    r = import_stream(
        H2 + loc("en", source=True) + loc("a", fallback="b") + loc("b", fallback="a"), project_root=proj
    )
    assert any("cycle" in str(e) for e in r.errors)


def test_a_translation_must_keep_the_sources_placeholders(proj):
    r = import_stream(BASE + s("ui.hello", "de", "Hallo {nom}"), project_root=proj)
    assert not r.ok and any("placeholders" in str(e) for e in r.errors)
    assert read_project_kinds(proj).strings == {}  # all or nothing


def test_unknown_locale_and_entity_are_refused(proj):
    r = import_stream(BASE + s("x", "fr", "y"), project_root=proj)
    assert any("unknown locale 'fr'" in str(e) for e in r.errors)
    r = import_stream(BASE + s("x", "en", "y", entity="ghost"), project_root=proj)
    assert any("unknown entity" in str(e) for e in r.errors)


def test_resolver_states_and_fallback(proj):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}"), project_root=proj)
    k = kinds(proj)
    assert L.resolve(k, "ui.hello", "", "en").origin == "own"
    own = L.resolve(k, "ui.hello", "", "de")
    assert (own.origin, own.text, own.locale) == ("own", "Hallo {name}", "de")
    fb = L.resolve(k, "ui.hello", "", "ru")
    assert (fb.origin, fb.text, fb.locale) == ("fallback", "Hello {name}", "en")
    assert L.resolve(k, "nope", "", "de").origin == "missing"
    base = L.resolve(k, "ui.hello", "", "en-US-tts")  # an overlay is not a gap
    assert (base.origin, base.locale) == ("base", "en")


def test_a_changed_source_makes_translations_stale(proj):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}"), project_root=proj)
    assert L.resolve(kinds(proj), "ui.hello", "", "de").origin == "own"
    import_stream(H2 + s("ui.hello", "en", "Hi {name}"), project_root=proj)  # only the source changes
    k = kinds(proj)
    r = L.resolve(k, "ui.hello", "", "de")
    assert (r.origin, r.text) == ("stale", "Hallo {name}")  # still shown, flagged for review
    assert {"key": "ui.hello", "needs": "stale"} in L.completeness(k, "de")["work"]
    # re-importing the same translation text without a hash must not silently make it fresh
    import_stream(H2 + s("ui.hello", "de", "Hallo {name}"), project_root=proj)
    assert L.resolve(kinds(proj), "ui.hello", "", "de").origin == "stale"
    # a new translation text is made against the current source
    import_stream(H2 + s("ui.hello", "de", "Hi {name}!"), project_root=proj)
    assert L.resolve(kinds(proj), "ui.hello", "", "de").origin == "own"


def test_plural_categories_come_from_the_locale(proj):
    import_stream(BASE + s("items.rivet.count", "ru", "{count} заклёпка", "one"), project_root=proj)
    k = kinds(proj)
    ru = L.completeness(k, "ru")
    needs = {w["key"] for w in ru["work"]}
    assert {"items.rivet.count#few", "items.rivet.count#many", "items.rivet.count#other"} <= needs
    assert "items.rivet.count#one" not in needs
    assert L.completeness(k, "de")["expected"] == 3  # one + other + hello; German needs no extra category
    assert L.completeness(k, "ru")["expected"] == 5


def test_a_category_the_source_lacks_is_not_an_orphan(proj):
    import_stream(BASE + s("items.rivet.count", "ru", "{count} заклёпки", "few"), project_root=proj)
    assert L.orphans(kinds(proj), "ru") == []
    import_stream(BASE + s("gone", "de", "weg"), project_root=proj)
    assert L.orphans(kinds(proj), "de") == ["gone"]


def test_overlay_has_no_gaps_and_layers_over_its_base(proj):
    import_stream(BASE + s("ui.hello", "en-US-tts", "Hello {name}, spoken"), project_root=proj)
    k = kinds(proj)
    assert L.completeness(k, "en-US-tts")["missing"] == 0
    assert L.resolve(k, "ui.hello", "", "en-US-tts").origin == "own"
    assert L.resolve(k, "items.rivet.count", "one", "en-US-tts").origin == "base"


def test_export_table_shapes(proj):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}") + s("items.rivet.count", "de", "{count} Niete", "one"), project_root=proj)
    k = kinds(proj)
    assert L.export_table(k, "de") == {"items.rivet.count#one": "{count} Niete", "ui.hello": "Hallo {name}"}
    eff = L.export_table(k, "de", effective=True)
    assert eff["items.rivet.count#other"] == "{count} rivets"  # gap filled from English
    assert list(L.export_table(k, "en")) == sorted(L.export_table(k, "en"))


def test_round_trip_is_byte_identical(proj, tmp_path):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}", context="greeting", max_length=20), project_root=proj)
    first = export_project(proj)
    assert first.startswith("---\nspec: curioshelf-import/2")
    other = tmp_path / "other"
    other.mkdir()
    assert import_stream(first, project_root=other).ok
    assert export_project(other) == first
    row = read_project_kinds(other).strings[("ui.hello", "", "de")]
    assert row["context"] == "greeting" and row["max_length"] == 20


def test_streams_without_text_stay_v1(proj):
    assert export_project(proj).startswith("---\nspec: curioshelf-import/1")


def test_prune_scopes_to_the_locales_in_the_stream(proj):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}"), project_root=proj)
    # the host re-sends the whole source; translations (not in the stream) must survive, stale source keys must go
    import_stream(H2 + s("ui.hello", "en", "Hello {name}"), project_root=proj, prune=True)
    k = kinds(proj)
    assert ("ui.hello", "", "de") in k.strings
    assert ("items.rivet.count", "one", "en") not in k.strings


def test_delete_a_locale_only_when_unused(proj):
    import_stream(BASE, project_root=proj)
    r = import_stream(H2 + "---\nrecord: locale\nid: en\nop: delete\n", project_root=proj)
    assert not r.ok
    r = import_stream(H2 + "---\nrecord: locale\nid: ru\nop: delete\n", project_root=proj)
    assert r.ok and "ru" not in kinds(proj).locales


def test_cli_locales_and_export_locale(proj, capsys):
    import_stream(BASE + s("ui.hello", "de", "Hallo {name}"), project_root=proj)
    assert cli(["locales", "--project", str(proj)]) == 0
    out = json.loads(capsys.readouterr().out)
    de = next(c for c in out["locales"] if c["locale"] == "de")
    assert out["source"] == "en" and de["own"] == 1 and de["fallback"] == 2 and de["missing"] == 0
    assert cli(["export-locale", "de", "--project", str(proj)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ui.hello": "Hallo {name}"}
    assert cli(["locales", "--project", str(proj), "--work", "ru"]) == 0
    ru = json.loads(capsys.readouterr().out)
    assert ru["locale"] == "ru" and {"key": "ui.hello", "needs": "fallback"} in ru["work"]
    assert cli(["export-locale", "xx", "--project", str(proj)]) == 1


def test_read_api_over_http(tmp_path):
    """A real server: push a /2 stream, then read the registry and a locale table back."""
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    pytest.importorskip("uvicorn")
    pytest.importorskip("fastapi")
    from curioshelf.importfmt.push import push

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = tmp_path / "srv"
    proc = subprocess.Popen(
        [sys.executable, "-m", "curioshelf.web.server", "--project", str(root), "--create", "--auth", "none", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url + "/api/v1/health", timeout=1).read()
                break
            except Exception:
                if proc.poll() is not None:
                    raise RuntimeError(proc.stdout.read().decode()) from None
                time.sleep(0.1)
        report = push(BASE + s("ui.hello", "de", "Hallo {name}"), base_dir=tmp_path, url=url, token=None)
        assert report["ok"], report

        def get(path: str):
            return json.loads(urllib.request.urlopen(url + path, timeout=5).read())

        reg = get("/api/v1/locales")
        de = next(x for x in reg["locales"] if x["id"] == "de")
        assert reg["source"] == "en" and de["completeness"]["own"] == 1 and de["fallback"] == "en"
        from curioshelf.importfmt.push import pull_locale

        assert pull_locale("de", url=url) == {"ui.hello": "Hallo {name}"}
        assert pull_locale("de", url=url, effective=True)["items.rivet.count#one"] == "{count} rivet"
        assert get("/api/v1/l10n/de") == {"locale": "de", "table": {"ui.hello": "Hallo {name}"}}
        assert get("/api/v1/l10n/de?effective=true")["table"]["items.rivet.count#other"] == "{count} rivets"
        assert get("/api/v1/l10n/ru?work=true")["expected"] == 5
        with pytest.raises(Exception):
            urllib.request.urlopen(url + "/api/v1/l10n/xx", timeout=5)
    finally:
        proc.kill()


def test_view_lists_review_rows_with_origin_and_filters(proj):
    from curioshelf.l10n import catalogue as L
    text = (BASE.replace(s("ui.hello", "en", "Hello {name}"), s("ui.hello", "en", "Hello {name}") + s("ui.bye", "en", "Bye"))
            + s("ui.hello", "de", "Hallo {name}", state="machine"))
    assert import_stream(text, project_root=proj).ok
    k = kinds(proj)
    v = L.view(k, "de")
    by = {r["key"]: r for r in v["rows"]}
    assert v["scopes"] == ["items", "ui"] and by["ui.hello"]["origin"] == "own" and by["ui.hello"]["state"] == "machine"
    assert by["ui.bye"]["origin"] == "fallback" and by["ui.bye"]["source"] == "Bye" and by["ui.bye"]["from"] == "en"
    assert L.view(k, "de", origin="fallback")["total"] == v["total"] - 1
    assert L.view(k, "de", scope="ui")["total"] == 2 and L.view(k, "de", q="hallo")["total"] == 1
    assert L.view(k, "de", limit=1)["rows"][0]["key"] == v["rows"][0]["key"] and L.view(k, "de", offset=1)["total"] == v["total"]
    assert L.view(k, "en")["total"] == 4 and L.view(k, "en-US-tts")["total"] == 0
