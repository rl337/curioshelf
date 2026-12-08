#!/bin/sh
# The project lives in /data/database; its blob store (media/cas) is /data/files.
set -eu
DB=/data/database
FILES=/data/files

for d in "$DB" "$FILES"; do
    [ -w "$d" ] || { echo "$d is not writable by uid $(id -u); chown it or run with --user" >&2; exit 1; }
done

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

if [ "${1:-}" = "serve" ]; then
    shift
    set -- curioshelf-web --project "$DB" --create --auth token --host 0.0.0.0 --port 8787 "$@"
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
fi
exec "$@"
