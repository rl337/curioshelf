"""Container healthcheck: ask the server on loopback (https first, then http); the certificate is not verified here."""

import ssl
import sys
import urllib.request

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE
for scheme in ("https", "http"):
    try:
        url = f"{scheme}://127.0.0.1:8787/api/v1/health"
        if urllib.request.urlopen(url, timeout=4, context=ctx if scheme == "https" else None).status == 200:
            sys.exit(0)
    except Exception:
        pass
sys.exit(1)
