"""Client-certificate (mutual TLS) authentication.

``--tls-client-ca`` makes the TLS handshake demand a client certificate signed by that CA; ``--tls-allow-cn`` then limits
which certificate subjects (common names) may connect, because one CA usually issues certificates for many things.
The check runs once per connection, before any request is read, so a refused client never reaches the API.
Imported only when mTLS is on (it needs uvicorn).
"""

from __future__ import annotations

import logging
import os
import ssl
from typing import Any

from uvicorn.protocols.http.h11_impl import H11Protocol

ALLOW_ENV = "CURIOSHELF_TLS_ALLOW_CN"  # comma separated; set by the server CLI so reload/worker processes see it
log = logging.getLogger("curioshelf.mtls")


def allowed_cns() -> frozenset[str]:
    return frozenset(
        c.strip() for c in os.environ.get(ALLOW_ENV, "").split(",") if c.strip()
    )


def common_name(ssl_object: ssl.SSLObject | ssl.SSLSocket | None) -> str | None:
    """The CN of the verified peer certificate, or None."""
    cert: dict[str, Any] = ssl_object.getpeercert() if ssl_object is not None else {}
    for rdn in (cert or {}).get("subject", ()):
        for key, value in rdn:
            if key == "commonName":
                return str(value)
    return None


class ClientCertProtocol(H11Protocol):
    """HTTP protocol that drops any connection whose client certificate CN is not on the allow list."""

    def connection_made(self, transport) -> None:  # type: ignore[no-untyped-def]
        super().connection_made(transport)
        cn = common_name(transport.get_extra_info("ssl_object"))
        if cn is None or cn not in allowed_cns():
            log.warning("refused client certificate CN=%r", cn)
            transport.abort()
