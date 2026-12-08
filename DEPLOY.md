# Standing up a CurioShelf host

One server process serves one project: the web UI, the REST API, and the import / blob endpoints.

## Install

    python3.12 -m venv /srv/curioshelf/venv        # curioshelf pins Python < 3.13
    /srv/curioshelf/venv/bin/pip install '/path/to/curioshelf[web]'

## Create the project and a token

    S=/srv/curioshelf/venv/bin
    $S/curioshelf-web issue-token --help                 # tokens go to a file, never argv
    # first run creates the project:  (Ctrl-C once it is up)
    $S/curioshelf-web --project /srv/curioshelf/pbd --create --auth token --host 127.0.0.1 --port 8787
    $S/curioshelf-web issue-token --project /srv/curioshelf/pbd --principal agent --out ~/agent.token

* Scopes: `--scopes project,tools,export,jobs`.  `project` is needed to write (import, blob upload), `tools` for tool execution.
  A read-only token: `--scopes export`.
* Issue one token per client (you, CI, Submediant) so each can be revoked on its own.
* With `--project` the server is fixed to that directory and every route that takes a server path (open/create/close
  project, import-by-path) answers 403.  Data arrives through `/import` and `/blobs`.
* The server refuses to bind a non-loopback address without `--auth token`.  It also refuses to carry tokens over plain
  http on a non-loopback address: use the TLS options below, or `--insecure-http` if a proxy in front terminates TLS.

`/srv/curioshelf/pbd/media/cas` is the blob store; point it at the big filer (symlink or mount) before the first import.

## Docker

    docker build -t curioshelf .          # behind a TLS-intercepting proxy add: --secret id=ca,src=/path/ca-bundle.crt
    docker run -d --name curioshelf --restart unless-stopped -p 8787:8787 \
        -v /srv/curioshelf/database:/data/database \
        -v /srv/curioshelf/files:/data/files \
        curioshelf
    docker exec curioshelf curioshelf-token > agent.token       # first run creates the project; extra flags: --principal ci --scopes export
    cp /srv/curioshelf/database/config/tls/server.crt .          # give this to clients

* `/data/database` is the project: SQLite universes (`c23s/universes/*.sqlite`), the kind catalogue, tokens and config.  Small; back it up.
* `/data/files` is the blob store (`media/cas` links to it).  Big; put it on the filer.
* The container runs as uid 10001, so the host folders must be writable by it (`chown 10001 ...`) or pass `--user $(id -u)`.
* Refuses to start if a folder is not writable or if `media/cas` already holds blobs (move them into `/data/files` first).
* Port 8787, token auth always on, healthcheck on `/api/v1/health`.
* **https by default** with a self-signed certificate in `/data/database/config/tls/` (survives restarts).  `-e CURIOSHELF_TLS_NAMES=curio.example.org,10.0.0.5`
  adds the names it must cover; `-e CURIOSHELF_TLS=files -e CURIOSHELF_TLS_CERT=/path -e CURIOSHELF_TLS_KEY=/path` (mounted files) uses yours;
  `-e CURIOSHELF_TLS=off` serves plain http for use behind a TLS-terminating proxy.
* Then load data with `push` as below.

## TLS

Tokens are bearer secrets, so the server speaks https itself:

    curioshelf-web --project DIR --auth token --host 0.0.0.0 --tls-self-signed --tls-name curio.example.org,10.0.0.5
    curioshelf-web --project DIR --auth token --host 0.0.0.0 --tls-cert fullchain.pem --tls-key privkey.pem

* `--tls-self-signed` makes `DIR/config/tls/server.crt` and `server.key` (ECDSA P-256, key mode 600, 825 days) the first
  time, reuses them after, and regenerates when `--tls-name` asks for a host the certificate does not cover or it is
  within 30 days of expiry.  It prints the certificate's SHA-256 fingerprint at startup.  Default names: localhost,
  127.0.0.1, ::1 and the machine's host name.
* Clients must trust that certificate: copy `server.crt` to them (it is public) and use
  `push --cafile server.crt`, `curl --cacert server.crt`, or add it to the browser/OS trust store.  Nothing else is
  needed; a self-signed certificate authenticates the server just as well when the client holds it.
* For a public name use a real certificate (`--tls-cert/--tls-key`, e.g. from Let's Encrypt), or terminate TLS in a proxy.
* `push` verifies https always, and refuses to send a token over plain http to anything but localhost.

## systemd

    [Service]
    User=curioshelf
    ExecStart=/srv/curioshelf/venv/bin/curioshelf-web --project /srv/curioshelf/pbd --auth token --host 127.0.0.1 --port 8787
    Restart=on-failure
    Environment=CURIOSHELF_MAX_BLOB_MB=512

## Loading data

From the machine that has the files (a blob is read from its own disk; the server never reads yours):

    python -m curioshelf.importfmt push pbd-assets.yaml --url https://curioshelf.example.org --token-file ~/agent.token [--cafile server.crt]
    python -m curioshelf.importfmt push pbd-assets.yaml --url ... --token-file ... --dry-run     # validate only

`push` hashes every `file:` cell, asks the server which blobs it lacks, uploads only those, and posts the stream with
`file:` rewritten to `digest:`.  It is idempotent: running it again changes nothing and uploads nothing.

If the blobs are already on the filer (rsync'd into `media/cas` first), post the stream directly with `digest:` cells:

    curl -sS -H "Authorization: Bearer $(cat ~/agent.token)" -H 'Content-Type: application/yaml' \
         --data-binary @stream.yaml 'https://curioshelf.example.org/api/v1/import?dry_run=true'

## API

| Call | Purpose |
|---|---|
| `GET /api/v1/health` | open, no token |
| `POST /api/v1/import?dry_run&continue_on_error&verify` | YAML stream; 200 on success, 422 with the same report on failure |
| `GET /api/v1/export` | the project as a stream |
| `POST /api/v1/blobs/missing` | `{"digests": [...]}` → `{"missing": [...]}` |
| `PUT /api/v1/blobs/{sha256}` | raw bytes; the hash is verified |
| `HEAD`/`GET /api/v1/blobs/{sha256}` | existence / download |

Limits: `CURIOSHELF_MAX_BLOB_MB` (256), `CURIOSHELF_MAX_STREAM_MB` (64).  The browser UI asks for the token on the first
401 and keeps it in localStorage.  Format details: `IMPORT_FORMAT.md`.
