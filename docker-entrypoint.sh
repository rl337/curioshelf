#!/bin/sh
# /data/database holds the projects (hub mode: one folder per project; single mode: the project itself);
# /data/files holds the blob stores (hub mode: one folder per project; single mode: the project's media/cas).
# CURIOSHELF_MODE=hub (default) | single
set -eu
# The folders default to the image layout; a host that keeps the filer paths inside the container (for example
# /mnt/bfd/curioshelf/database and .../files) sets CURIOSHELF_DATABASE and CURIOSHELF_FILES to those paths.
DB="${CURIOSHELF_DATABASE:-/data/database}"
FILES="${CURIOSHELF_FILES:-/data/files}"
MODE="${CURIOSHELF_MODE:-hub}"
case "$MODE" in hub|single) ;; *) echo "CURIOSHELF_MODE must be hub or single" >&2; exit 1 ;; esac

for d in "$DB" "$FILES"; do
    [ -w "$d" ] || { echo "$d is not writable by uid $(id -u); chown it or run with --user" >&2; exit 1; }
done

if [ "$MODE" = hub ]; then
    # a one-project layout from before multi-project hosting: move it into <name>/ (renames, so it is quick)
    if [ -f "$DB/curioshelf.json" ]; then
        curioshelf-web migrate-layout --db "$DB" --files "$FILES" --name "${CURIOSHELF_LEGACY_PROJECT:-pale-blue-dot}"
    fi
else
    mkdir -p "$DB/media"
    if [ -L "$DB/media/cas" ]; then
        [ "$(readlink "$DB/media/cas")" = "$FILES" ] || { echo "$DB/media/cas points somewhere other than $FILES" >&2; exit 1; }
    elif [ -e "$DB/media/cas" ]; then
        # an old project that kept blobs next to the database: refuse rather than hide them
        if [ -n "$(ls -A "$DB/media/cas")" ]; then
            echo "$DB/media/cas already holds blobs; move them into $FILES and remove it" >&2
            exit 1
        fi
        rmdir "$DB/media/cas"
        ln -s "$FILES" "$DB/media/cas"
    else
        ln -s "$FILES" "$DB/media/cas"
    fi
fi

if [ "${1:-}" = "serve" ]; then
    shift
    # auth: mtls when a client CA is configured (the certificate is the credential), else bearer tokens
    AUTH="${CURIOSHELF_AUTH:-token}"
    [ -z "${CURIOSHELF_TLS_CLIENT_CA:-}" ] || AUTH="${CURIOSHELF_AUTH:-mtls}"
    if [ "$MODE" = hub ]; then
        set -- curioshelf-web --projects-root "$DB" --files-root "$FILES" --auth "$AUTH" --host 0.0.0.0 --port 8787 "$@"
    else
        set -- curioshelf-web --project "$DB" --create --auth "$AUTH" --host 0.0.0.0 --port 8787 "$@"
    fi
    # CURIOSHELF_TLS: self-signed (default) | files (CURIOSHELF_TLS_CERT + CURIOSHELF_TLS_KEY) | off (a proxy terminates TLS)
    case "${CURIOSHELF_TLS:-self-signed}" in
        self-signed)
            set -- "$@" --tls-self-signed
            # hosts the certificate must cover, comma separated; localhost and the container name are always included
            [ -z "${CURIOSHELF_TLS_NAMES:-}" ] || set -- "$@" --tls-name "$CURIOSHELF_TLS_NAMES"
            ;;
        files)
            : "${CURIOSHELF_TLS_CERT:?CURIOSHELF_TLS=files needs CURIOSHELF_TLS_CERT}"
            : "${CURIOSHELF_TLS_KEY:?CURIOSHELF_TLS=files needs CURIOSHELF_TLS_KEY}"
            set -- "$@" --tls-cert "$CURIOSHELF_TLS_CERT" --tls-key "$CURIOSHELF_TLS_KEY"
            ;;
        off) set -- "$@" --insecure-http ;;
        *) echo "CURIOSHELF_TLS must be self-signed, files or off" >&2; exit 1 ;;
    esac
    if [ -n "${CURIOSHELF_TLS_CLIENT_CA:-}" ]; then
        # mutual TLS: clients must present a certificate signed by this CA whose common name is on the list
        : "${CURIOSHELF_TLS_ALLOW_CN:?CURIOSHELF_TLS_CLIENT_CA needs CURIOSHELF_TLS_ALLOW_CN (comma separated common names)}"
        set -- "$@" --tls-client-ca "$CURIOSHELF_TLS_CLIENT_CA" --tls-allow-cn "$CURIOSHELF_TLS_ALLOW_CN"
    fi
fi
exec "$@"
