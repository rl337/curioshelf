# CurioShelf web server.
#
#   docker build -t curioshelf .
#   docker run -d --name curioshelf -p 8787:8787 \
#       -v /srv/curioshelf/database:/data/database -v /srv/curioshelf/files:/data/files curioshelf
#   docker exec curioshelf curioshelf-token            # prints a bearer token (first run creates the project)
#
# It serves https.  By default it makes a self-signed certificate in /data/database/config/tls (clients use server.crt as
# their CA); CURIOSHELF_TLS=files with CURIOSHELF_TLS_CERT/_KEY uses yours; CURIOSHELF_TLS=off for plain http behind a proxy.
# CURIOSHELF_TLS_NAMES=curio.example.org,10.0.0.5 adds the names the self-signed certificate must cover.
# Mutual TLS: CURIOSHELF_TLS=files + CURIOSHELF_TLS_CLIENT_CA=/tls/ca.crt + CURIOSHELF_TLS_ALLOW_CN=curioshelf-client; the client
# certificate is then the credential (no tokens).  A root-only key file needs `--user root`.
#
# /data/database  SQLite universes (c23s/universes/*.sqlite), kind catalogue, tokens, project config.  Small, back it up.
# /data/files     the blob store (content-addressed, sha256).  Big: put it on the filer.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CURIOSHELF_DATA=/data

WORKDIR /opt/curioshelf
COPY pyproject.toml README.md ./
COPY curioshelf ./curioshelf
# optional build secret `ca`: a CA bundle for builds behind a TLS-intercepting proxy
#   docker build --secret id=ca,src=/path/ca-bundle.crt ...
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install ".[web]" \
    && useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin curioshelf \
    && mkdir -p /data/database /data/files \
    && chown -R curioshelf /data

COPY docker-entrypoint.sh docker-healthcheck.py /usr/local/bin/
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && printf '#!/bin/sh\nif [ "${CURIOSHELF_MODE:-hub}" = single ]; then exec curioshelf-web issue-token --project "${CURIOSHELF_DATABASE:-/data/database}" --create "$@"; fi\nexec curioshelf-web issue-token --projects-root "${CURIOSHELF_DATABASE:-/data/database}" "$@"\n' > /usr/local/bin/curioshelf-token \
    && chmod 0755 /usr/local/bin/curioshelf-token

# the commit this image was built from, reported by /api/v1/health:  docker build --build-arg GIT_COMMIT=$(git rev-parse HEAD) .
ARG GIT_COMMIT=unknown
ENV CURIOSHELF_COMMIT=$GIT_COMMIT
LABEL org.opencontainers.image.revision=$GIT_COMMIT

USER curioshelf
VOLUME ["/data/database", "/data/files"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD ["python", "/usr/local/bin/docker-healthcheck.py"]
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["serve"]
