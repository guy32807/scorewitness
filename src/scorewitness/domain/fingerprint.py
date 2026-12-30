"""One way to turn a value into bytes, and bytes into a name. Everything that is compared is compared by this."""

import hashlib
import json
from typing import Any


def canonical(value: Any) -> bytes:
    """The same value always gives the same bytes: sorted keys, no spaces, plain UTF-8."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()
