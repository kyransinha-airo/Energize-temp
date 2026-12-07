"""File-based implementation of the repository ports, reading the mock data pack.

Layout and columns: docs/DATA_CONTRACT.md. File paths in returned models are rewritten to be
relative to the data directory, so they can be passed straight to LocalDocumentStore.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from energize.domain.application import ApplicationForm, Resubmission
from energize.domain.land import LandRecord, Parcel
from energize.domain.network import (
    CorrespondenceMeta,
    ExistingGenerator,
    LineSection,
    PlannedUpgrade,
    QueueProject,
    QueueStatusEvent,
    StudyReportMeta,
)
from energize.repository.base import NotFoundError
from energize.services.calendar import BusinessCalendar

log = logging.getLogger(__name__)

_TRUE = {"true", "1", "yes", "y"}


def _rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise NotFoundError(f"data file missing: {path}")
    with path.open(newline="", encoding="utf-8-sig") as fh:
        # Empty cells become None so optional model fields validate.
        return [
            {k.strip(): (v.strip() if v and v.strip() else None) for k, v in row.items()}
            for row in csv.DictReader(fh)
        ]


def _split(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(";") if p.strip()]


def _rel(folder: str, file: str | None) -> str | None:
    return f"{folder}/{file}" if file else None


class LocalRepository:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)

    # --- applications ------------------------------------------------------------------------

    def _app_dir(self, application_id: str) -> Path:
        return self.data_dir / "applications" / application_id

    def get_application(self, application_id: str) -> ApplicationForm:
        path = self._app_dir(application_id) / "phase_a" / "application.json"
        if not path.exists():
            raise NotFoundError(f"application {application_id} not found at {path}")
        return ApplicationForm.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def get_resubmission(self, application_id: str) -> Resubmission:
        path = self._app_dir(application_id) / "phase_b" / "resubmission.json"
        if not path.exists():
            raise NotFoundError(f"resubmission for {application_id} not found at {path}")
        return Resubmission.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def application_document_path(self, application_id: str, phase: str, file: str) -> str:
        return f"applications/{application_id}/phase_{phase.lower()}/documents/{file}"

    # --- network and queue -------------------------------------------------------------------

    @cached_property
    def _line_sections(self) -> dict[str, LineSection]:
        rows = _rows(self.data_dir / "network" / "line_sections.csv")
        return {r["line_section_id"]: LineSection.model_validate(r) for r in rows}

    def get_line_section(self, line_section_id: str) -> LineSection:
        try:
            return self._line_sections[line_section_id]
        except KeyError as exc:
            raise NotFoundError(f"line section {line_section_id}") from exc

    def list_existing_generation(self, line_section_id: str) -> list[ExistingGenerator]:
        rows = _rows(self.data_dir / "network" / "existing_generation.csv")
        gens = [ExistingGenerator.model_validate(r) for r in rows]
        return [g for g in gens if g.line_section_id == line_section_id]

    @cached_property
    def _queue(self) -> list[QueueProject]:
        return [
            QueueProject.model_validate(r) for r in _rows(self.data_dir / "queue" / "queue.csv")
        ]

    def list_queue(self) -> list[QueueProject]:
        return list(self._queue)

    def get_queue_project(self, queue_id: str) -> QueueProject:
        for p in self._queue:
            if p.queue_id == queue_id:
                return p
        raise NotFoundError(f"queue project {queue_id}")

    def get_queue_status_history(self, queue_id: str) -> list[QueueStatusEvent]:
        rows = _rows(self.data_dir / "queue" / "status_history.csv")
        events = [QueueStatusEvent.model_validate(r) for r in rows if r["queue_id"] == queue_id]
        return sorted(events, key=lambda e: e.effective_date)

    @cached_property
    def _correspondence(self) -> list[CorrespondenceMeta]:
        rows = _rows(self.data_dir / "queue" / "correspondence" / "index.csv")
        return [
            CorrespondenceMeta.model_validate(
                {**r, "file": _rel("queue/correspondence", r["file"])}
            )
            for r in rows
        ]

    def list_queue_correspondence(self, queue_id: str) -> list[CorrespondenceMeta]:
        return sorted(
            (c for c in self._correspondence if c.queue_id == queue_id), key=lambda c: c.date
        )

    def get_correspondence(self, doc_id: str) -> CorrespondenceMeta:
        for c in self._correspondence:
            if c.doc_id == doc_id:
                return c
        raise NotFoundError(f"correspondence {doc_id}")

    # --- planning ----------------------------------------------------------------------------

    @cached_property
    def _studies(self) -> list[StudyReportMeta]:
        rows = _rows(self.data_dir / "studies" / "index.csv")
        return [
            StudyReportMeta.model_validate({**r, "file": _rel("studies", r["file"])}) for r in rows
        ]

    def list_study_reports(self, line_section_id: str) -> list[StudyReportMeta]:
        return [s for s in self._studies if s.line_section_id == line_section_id]

    def get_study_report(self, study_id: str) -> StudyReportMeta:
        for s in self._studies:
            if s.study_id == study_id:
                return s
        raise NotFoundError(f"study report {study_id}")

    @cached_property
    def _upgrades(self) -> list[PlannedUpgrade]:
        rows = _rows(self.data_dir / "upgrades" / "planned_upgrades.csv")
        return [PlannedUpgrade.model_validate(r) for r in rows]

    def list_planned_upgrades(self, line_section_id: str) -> list[PlannedUpgrade]:
        return [u for u in self._upgrades if u.line_section_id == line_section_id]

    def get_planned_upgrade(self, upgrade_id: str) -> PlannedUpgrade:
        for u in self._upgrades:
            if u.upgrade_id == upgrade_id:
                return u
        raise NotFoundError(f"planned upgrade {upgrade_id}")

    # --- land --------------------------------------------------------------------------------

    def get_parcel(self, parcel_id: str) -> Parcel:
        for r in _rows(self.data_dir / "land" / "parcels.csv"):
            if r["parcel_id"] == parcel_id:
                return Parcel.model_validate(r)
        raise NotFoundError(f"parcel {parcel_id}")

    @cached_property
    def _land_index(self) -> dict[str, LandRecord]:
        out: dict[str, LandRecord] = {}
        for r in _rows(self.data_dir / "land" / "index.csv"):
            r = {
                **r,
                "references": _split(r.get("references")),
                "file": _rel("land", r.get("file")),
            }
            rec = LandRecord.model_validate(r)
            out[rec.record_id] = rec
        return out

    def get_land_record(self, record_id: str) -> LandRecord:
        try:
            return self._land_index[record_id]
        except KeyError as exc:
            raise NotFoundError(f"land record {record_id} is not in the land index") from exc

    def list_land_records_releasing(self, record_id: str) -> list[LandRecord]:
        return [r for r in self._land_index.values() if r.releases_record_id == record_id]

    # --- tariff text and calendar ------------------------------------------------------------

    def get_tariff_clause(self, section_id: str) -> str:
        path = self.data_dir / "tariff" / "clauses" / f"{section_id}.txt"
        if not path.exists():
            raise NotFoundError(f"tariff clause {section_id}")
        return path.read_text(encoding="utf-8")

    @cached_property
    def _calendar(self) -> BusinessCalendar:
        path = self.data_dir / "calendar" / "business_days.csv"
        if not path.exists():
            log.warning("No operator calendar at %s; falling back to Mon-Fri", path)
            return BusinessCalendar.weekdays()
        rows = _rows(path)
        dates = [date.fromisoformat(r["date"]) for r in rows]
        business = [
            date.fromisoformat(r["date"])
            for r in rows
            if (r["is_business_day"] or "").lower() in _TRUE
        ]
        return BusinessCalendar(business_days=business, covered_range=(min(dates), max(dates)))

    def get_calendar(self) -> BusinessCalendar:
        return self._calendar


class LocalDocumentStore:
    """Reads text-based PDFs (ASM-08) with pypdf. Plain .txt files are accepted too, with pages
    separated by form-feed characters, which keeps test fixtures small."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self._cache: dict[str, list[str]] = {}

    def read_pages(self, path: str) -> list[str]:
        if path in self._cache:
            return self._cache[path]
        full = (self.data_dir / path).resolve()
        if not full.is_relative_to(self.data_dir.resolve()):
            raise NotFoundError(f"{path} is outside the data directory")
        if not full.exists():
            raise NotFoundError(f"document not found: {path}")
        if full.suffix.lower() == ".pdf":
            pages = [page.extract_text() or "" for page in PdfReader(full).pages]
        else:
            pages = full.read_text(encoding="utf-8").split("\f")
        self._cache[path] = pages
        return pages
