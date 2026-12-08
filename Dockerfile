# CurioShelf web server.
#
#   docker build -t curioshelf .
#   docker run -d --name curioshelf -p 8787:8787 \
#       -v /srv/curioshelf/database:/data/database -v /srv/curioshelf/files:/data/files curioshelf
#   docker exec curioshelf curioshelf-token            # prints a bearer token (first run creates the project)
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

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && printf '#!/bin/sh\nexec curioshelf-web issue-token --project /data/database --create "$@"\n' > /usr/local/bin/curioshelf-token \
    && chmod 0755 /usr/local/bin/curioshelf-token

USER curioshelf
VOLUME ["/data/database", "/data/files"]
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/api/v1/health', timeout=4).status==200 else 1)"
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["curioshelf-web", "--project", "/data/database", "--create", "--auth", "token", "--host", "0.0.0.0", "--port", "8787"]
