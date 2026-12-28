"""Connection parameters for the libpq-backed PostgreSQL driver."""

import certifi
from sqlalchemy.engine import URL


def psycopg_connect_args(url: URL) -> dict[str, str]:
    """Require verified TLS and channel binding on Neon connections."""
    if not (url.host or "").endswith(".neon.tech"):
        return {}

    # libpq's host and hostaddr query options can override the URL authority.
    if any(key in url.query for key in ("host", "hostaddr", "service")):
        raise ValueError("Neon connection host must be specified in the URL authority.")

    return {
        "sslmode": "verify-full",
        "sslrootcert": certifi.where(),
        "channel_binding": "require",
    }
