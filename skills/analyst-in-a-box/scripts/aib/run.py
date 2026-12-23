"""Retired: the old `aib run` state machine was removed (card 2).

Closure and add-up checks live in `aib.checks` and are exposed as `aib check <name>`.
`_hash` and `fingerprint` remain as pure utilities used by knowledge/report pages.

`run` is intentionally None (not callable) so legacy imports collect without restoring the state machine.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


class PreviousWindowError(ValueError):
    """Named error kept for type identity; the path that raised it is retired."""


# Retired entrypoint — present as None so `from aib.run import run` still resolves.
run = None


def _hash(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else None


def fingerprint(state: dict) -> str:
    """SHA-256 of a run-shaped record without created_at / fingerprint, first 12 hex digits."""
    payload = {k: v for k, v in state.items() if k not in ("created_at", "fingerprint", "earlier_findings")}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
