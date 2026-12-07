"""Application package as submitted (BRD section 11: application form JSON plus PDF attachments)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any

from energize.domain.common import Model


class Technology(StrEnum):
    SOLAR = "solar"
    STORAGE = "storage"
    SOLAR_PLUS_STORAGE = "solar_plus_storage"


class ExportMode(StrEnum):
    FULL = "full"
    LIMITED = "limited"
    NONE = "none"


class Attachment(Model):
    doc_id: str
    document_type: str  # key into config document_types
    file: str  # path relative to the application's documents folder


class ApplicationForm(Model):
    """Structured application form. Field names are referenced from config/tariff.yaml."""

    application_id: str
    received_date: date
    applicant_name: str
    technology: Technology
    generation_capacity_mw: float
    storage_capacity_mw: float | None = None
    export_mode: ExportMode
    export_limit_mw: float | None = None
    requested_in_service_date: date
    feeder_id: str
    line_section_id: str
    # ASM-04: the proposed route is supplied as a list of parcels crossed. Per BR-004 a parcel
    # touched only at a corner counts as crossed, so it must appear here.
    route_parcels: list[str]
    # Where the route runs within each parcel. AG-02 needs this to judge a conflict with an
    # easement strip; ASM-04 alone (a parcel list) is not enough (OQ-13).
    route_description: str | None = None
    attachments: list[Attachment]

    def form_value(self, field: str) -> Any:
        if field not in type(self).model_fields:
            raise KeyError(f"unknown form field {field!r}")
        return getattr(self, field)


class Resubmission(Model):
    """Phase B response package (BRD section 11: JSON and PDF)."""

    application_id: str
    received_date: date
    responds_to_letter_id: str
    revised_form: ApplicationForm
    attachments: list[Attachment]  # new or replaced documents only
    cover_note: str | None = None
