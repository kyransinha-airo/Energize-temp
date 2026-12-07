"""Operator network, queue, study and upgrade records (BRD section 11)."""

from __future__ import annotations

from datetime import date

from energize.domain.common import Model


class LineSection(Model):
    line_section_id: str
    feeder_id: str
    peak_load_mw: float
    available_fault_current_ka: float
    transformer_rating_mva: float | None = None


class ExistingGenerator(Model):
    generator_id: str
    line_section_id: str
    capacity_mw: float
    technology: str


class QueueStatusEvent(Model):
    queue_id: str
    effective_date: date
    status: str  # e.g. entered, active, suspended, withdrawn
    note: str | None = None


class QueueProject(Model):
    """A queue entry. The applicant itself appears in the queue so "ahead" can be computed."""

    queue_id: str
    application_id: str | None = None  # set when the queue entry is an application under review
    line_section_id: str
    queue_position: int
    capacity_mw: float
    technology: str
    entered_queue_date: date
    current_status: str


class CorrespondenceMeta(Model):
    doc_id: str
    queue_id: str
    date: date
    kind: str  # e.g. withdrawal_request, deficiency_letter
    file: str


class StudyReportMeta(Model):
    """Index entry only. Conclusions (e.g. hosting capacity) are read from the report by AG-01."""

    study_id: str
    line_section_id: str  # ASM-02: study reports name the line section they cover
    study_date: date
    title: str
    file: str


class PlannedUpgrade(Model):
    upgrade_id: str
    line_section_id: str
    description: str
    planned_in_service_date: date
    status: str
