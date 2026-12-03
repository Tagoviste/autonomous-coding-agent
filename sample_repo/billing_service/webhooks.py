"""Partner payment webhook verification.

Brownfield legacy module: uses deprecated MD5 hashing and non-constant-time
string equality (`==`), exposing a timing side-channel.
"""

import hashlib


def verify_webhook_signature(payload: bytes, signature: str, secret: str) -> bool:
    """Verify partner webhook payload signature (DEPRECATED MD5 implementation)."""
    expected = hashlib.md5(secret.encode("utf-8") + payload).hexdigest()
    return expected == signature
