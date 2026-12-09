"""``python -m curioshelf.importfmt push``: send a stream and its blobs to a running CurioShelf server.

``file:`` cells are resolved on *this* machine: each blob is hashed, the server is asked which it lacks
(``/blobs/missing``), only those are uploaded (``PUT /blobs/{sha256}``), and the stream is posted with every
``file:`` rewritten to ``digest:``.  The server never reads our disk.  Standard library only.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from curioshelf.importfmt.records import normalise_digest

_BATCH = 2000


class PushError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _local(base: str) -> bool:
    host = urllib.parse.urlsplit(base).hostname or ""
    return host in ("localhost", "::1") or host.startswith("127.")


class Client:
    def __init__(
        self,
        url: str,
        token: str | None = None,
        timeout: float = 600.0,
        cafile: Path | None = None,
        cert: Path | None = None,
        project: str | None = None,
    ) -> None:
        # a multi-project server keeps each project under /api/v1/projects/<name>
        self.base = (
            url.rstrip("/") + "/api/v1" + (f"/projects/{project}" if project else "")
        )
        self.token, self.timeout = token, timeout
        # https is always verified: against the system CAs, or against ``cafile`` (e.g. a self-signed server certificate)
        self.context = ssl.create_default_context(
            cafile=str(cafile) if cafile else None
        )
        if cert:  # PEM holding the certificate, then its private key (or just the certificate, with the key alongside)
            self.context.load_cert_chain(str(cert))
        if token and self.base.startswith("http://") and not _local(self.base):
            raise PushError(
                "refusing to send a bearer token over plain http to a remote host; use an https URL"
            )

    def call(
        self,
        method: str,
        path: str,
        data: bytes | None = None,
        ctype: str | None = None,
        ok=(200,),
    ):
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(
                req, timeout=self.timeout, context=self.context
            ) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in ok:
                return e.code, body
            raise PushError(
                f"{method} {path}: HTTP {e.code} {body[:500].decode('utf-8', 'replace')}"
            ) from None
        except urllib.error.URLError as e:
            hint = ""
            if isinstance(e.reason, ssl.SSLCertVerificationError):
                hint = " (pass --cafile with the server's certificate if it is self-signed)"
            raise PushError(f"{method} {path}: {e.reason}{hint}") from None
        except (http.client.HTTPException, ConnectionError) as e:
            # e.g. a server that requires a client certificate closes the connection when we have none that it accepts
            raise PushError(
                f"{method} {path}: connection closed by the server ({type(e).__name__}); "
                "if it requires a client certificate, pass --cert (and --cafile)"
            ) from None

    def missing(self, digests: list[str]) -> list[str]:
        out: list[str] = []
        for i in range(0, len(digests), _BATCH):
            body = json.dumps({"digests": digests[i : i + _BATCH]}).encode()
            _, raw = self.call("POST", "/blobs/missing", body, "application/json")
            out += json.loads(raw)["missing"]
        return out

    def put_blob(self, digest: str, path: Path) -> None:
        self.call(
            "PUT", f"/blobs/{digest}", path.read_bytes(), "application/octet-stream"
        )


def pull_locale(
    locale: str,
    *,
    url: str,
    token: str | None = None,
    cafile: Path | None = None,
    cert: Path | None = None,
    project: str | None = None,
    effective: bool = False,
    fresh_only: bool = False,
) -> dict[str, str]:
    """One locale of a running server as ``{key#variant: text}`` (the same table ``export-locale`` writes locally)."""
    client = Client(url, token, cafile=cafile, cert=cert, project=project)
    query = "&".join(
        q for q, on in (("effective=true", effective), ("include_stale=false", fresh_only)) if on
    )
    _, raw = client.call(
        "GET", f"/l10n/{urllib.parse.quote(locale, safe='')}" + (f"?{query}" if query else "")
    )
    return json.loads(raw)["table"]


def push(
    text: str,
    *,
    base_dir: Path,
    url: str,
    token: str | None = None,
    dry_run: bool = False,
    continue_on_error: bool = False,
    verify: bool = False,
    cafile: Path | None = None,
    cert: Path | None = None,
    project: str | None = None,
    origin: str | None = None,
    kind: str | None = None,
    run_id: str | None = None,
    note: str | None = None,
    prune: bool = False,
    log: Callable[[str], None] = lambda _m: None,
) -> dict[str, Any]:
    """Upload what the server lacks, then import.  Returns the server's report (plus ``uploaded``/``blobs``)."""
    docs = [d for d in yaml.load_all(text, Loader=yaml.CSafeLoader) if d is not None]
    local: dict[str, Path] = {}
    for d in docs:
        if not (isinstance(d, dict) and d.get("record") == "cell" and "file" in d):
            continue
        path = Path(str(d["file"]))
        path = path if path.is_absolute() else base_dir / path
        if not path.is_file():
            raise PushError(
                f"cell {d.get('entity')}/{d.get('state')}: file not found: {path}"
            )
        claimed = normalise_digest(d["sha256"]) if d.get("sha256") else None
        actual = _sha256(path)
        if claimed and claimed != actual:
            raise PushError(
                f"{path}: sha256 {claimed[:12]}… does not match the file ({actual[:12]}…)"
            )
        local[str(path)] = path
        d.pop("file", None)
        d.pop("sha256", None)
        d["digest"] = f"sha256:{actual}"

    by_digest: dict[str, Path] = {}
    for p in local.values():
        by_digest.setdefault(_sha256(p), p)

    client = Client(url, token, cafile=cafile, cert=cert, project=project)
    uploaded = 0
    if not dry_run:
        for dg in client.missing(sorted(by_digest)):
            log(f"upload {dg[:12]}… {by_digest[dg]}")
            client.put_blob(dg, by_digest[dg])
            uploaded += 1

    body = yaml.safe_dump_all(
        docs, sort_keys=False, allow_unicode=True, width=10**6
    ).encode("utf-8")
    query = "&".join(
        f"{k}=true"
        for k, v in (
            ("dry_run", dry_run),
            ("continue_on_error", continue_on_error),
            ("verify", verify),
            ("prune", prune),
        )
        if v
    )
    for k, v in (
        ("origin", origin),
        ("kind", kind),
        ("run_id", run_id),
        ("note", note),
    ):
        if v:
            query += (
                "&" if query else ""
            ) + f"{k}={urllib.parse.quote(str(v), safe='')}"
    _, raw = client.call(
        "POST",
        "/import" + (f"?{query}" if query else ""),
        body,
        "application/yaml",
        ok=(200, 422),
    )
    report = json.loads(raw)
    report["blobs"] = len(by_digest)
    report["uploaded"] = uploaded
    return report
