"""Pinned model and agent outputs (NFR-002: the demo reproduces without calling a model again).

Outputs are keyed by capability and a fingerprint of the exact inputs. In live mode every output
is recorded; in replay mode only recorded outputs are returned and no model is called. Engineer
decisions are not stored here: they live in the case record, so replaying an output and then
the case's decisions reproduces the reviewed state.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class PinnedOutputMissing(LookupError):
    pass


def fingerprint(payload: Any) -> str:
    """Stable hash of JSON-serialisable inputs (sorted keys, no whitespace variance)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


class PinnedOutputStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root) / "pinned"

    def _path(self, capability_id: str, key: str) -> Path:
        return self.root / capability_id / f"{key}.json"

    def get(self, capability_id: str, key: str) -> dict[str, Any]:
        path = self._path(capability_id, key)
        if not path.exists():
            raise PinnedOutputMissing(f"no pinned output for {capability_id} {key}")
        return json.loads(path.read_text(encoding="utf-8"))

    def has(self, capability_id: str, key: str) -> bool:
        return self._path(capability_id, key).exists()

    def put(self, capability_id: str, key: str, output: dict[str, Any]) -> None:
        path = self._path(capability_id, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(output, indent=2, sort_keys=True, default=str), encoding="utf-8")
