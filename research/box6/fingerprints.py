"""Stable roster identifier without republishing the source rider names."""

from hashlib import sha256
import json


def roster_hash(pairs):
    names = sorted((int(n), str(v)) for n, v in pairs)
    return sha256(
        json.dumps(names, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
