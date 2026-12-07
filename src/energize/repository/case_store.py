"""Persistence for case records, and phase reset from pre-loaded snapshots (NFR-008).

The PoC stores each case as one JSON file. A PostgreSQL implementation (WBS 2.1) replaces this
behind the same small interface.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from energize.domain.case import CaseRecord
from energize.domain.common import Phase
from energize.repository.base import NotFoundError


class CaseStore(Protocol):
    def get(self, application_id: str) -> CaseRecord: ...
    def save(self, case: CaseRecord) -> None: ...
    def list_ids(self) -> list[str]: ...


class InMemoryCaseStore:
    def __init__(self) -> None:
        self._cases: dict[str, str] = {}

    def get(self, application_id: str) -> CaseRecord:
        try:
            return CaseRecord.model_validate_json(self._cases[application_id])
        except KeyError as exc:
            raise NotFoundError(f"no case for {application_id}") from exc

    def save(self, case: CaseRecord) -> None:
        self._cases[case.application_id] = case.model_dump_json()

    def list_ids(self) -> list[str]:
        return sorted(self._cases)


class JsonFileCaseStore:
    def __init__(self, state_dir: Path) -> None:
        self.dir = Path(state_dir) / "cases"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, application_id: str) -> Path:
        return self.dir / f"{application_id}.json"

    def get(self, application_id: str) -> CaseRecord:
        path = self._path(application_id)
        if not path.exists():
            raise NotFoundError(f"no case for {application_id}")
        return CaseRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, case: CaseRecord) -> None:
        tmp = self._path(case.application_id).with_suffix(".tmp")
        tmp.write_text(case.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self._path(case.application_id))

    def list_ids(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.json"))


def seed_path(data_dir: Path, application_id: str, phase: Phase) -> Path:
    """Pre-loaded state for the start of a phase: data/seed/<application_id>/phase_<x>.json."""
    return Path(data_dir) / "seed" / application_id / f"phase_{phase.value.lower()}.json"


def reset_case(store: CaseStore, data_dir: Path, application_id: str, phase: Phase) -> CaseRecord:
    """NFR-008: put a case back to the pre-loaded state at the start of either phase."""
    path = seed_path(data_dir, application_id, phase)
    if not path.exists():
        raise NotFoundError(
            f"no seed snapshot at {path}; export one from a reviewed run "
            "(see docs/DATA_CONTRACT.md)"
        )
    case = CaseRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))
    store.save(case)
    return case
