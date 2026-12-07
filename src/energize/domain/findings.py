"""Typed results produced by services, model calls and agents.

These are the payloads that an engineer approves or overrides (SV-05 wraps them in a Finding).
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from energize.domain.common import Model, SourceRef, ValueOrigin

ScalarValue = str | int | float | list[str] | None


# --- SV-01 -----------------------------------------------------------------------------------


class TrackAssignment(Model):
    track_id: str | None  # None means no rule matched (FR-004)
    routed_to_engineer: bool
    reason: str
    capacity_mw: float
    capacity_source: SourceRef
    technology: str
    export_mode: str
    tariff_section: str | None = None


class ChecklistItem(Model):
    document_type: str
    name: str
    tariff_section: str
    present: bool
    doc_id: str | None = None


class Checklist(Model):
    track_id: str
    items: list[ChecklistItem]

    @property
    def missing(self) -> list[ChecklistItem]:
        return [i for i in self.items if not i.present]


# --- LLM-01 ----------------------------------------------------------------------------------


class ExtractedValue(Model):
    doc_id: str
    document_type: str
    field: str
    value: ScalarValue
    unit: str | None = None
    found: bool  # FR-007: False means the document does not state it; value is then None
    page: int | None = None  # FR-006
    quote: str | None = None
    origin: ValueOrigin = ValueOrigin.EXTRACTED
    formula: str | None = None  # set for derived (calculated) values
    inputs: list[str] = []  # fields a derived value was calculated from


class DocumentExtraction(Model):
    doc_id: str
    document_type: str
    values: list[ExtractedValue]

    def get(self, field: str) -> ExtractedValue | None:
        return next((v for v in self.values if v.field == field), None)


# --- SV-02 -----------------------------------------------------------------------------------


class DeficiencyKind(StrEnum):
    MISSING_DOCUMENT = "missing_document"
    VALUE_MISMATCH = "value_mismatch"
    VALUE_NOT_FOUND = "value_not_found"
    SITE_CONTROL_GAP = "site_control_gap"  # FR-011: route parcel not covered by site control
    NEW_ISSUE = "new_issue"  # FR-034: raised by AG-03 on a resubmission


class Deficiency(Model):
    deficiency_id: str  # deterministic, so repeat runs produce identical IDs (NFR-001)
    kind: DeficiencyKind
    description: str
    tariff_section: str  # FR-010
    sources: list[SourceRef]  # OBJ-02: the document(s) it was found in
    rule_id: str | None = None
    form_value: ScalarValue = None
    document_value: ScalarValue = None
    parcel_id: str | None = None


class ConsistencyResult(Model):
    deficiencies: list[Deficiency]
    uncovered_route_parcels: list[str]  # input to AG-02 (FR-011 -> FR-012)
    verified_capacity_mw: float | None
    verified_capacity_source: SourceRef | None


# --- SV-03 -----------------------------------------------------------------------------------


class ScreenOutcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_EVALUATED = "not_evaluated"  # disabled or missing input; never shown as a pass


class ScreenInput(Model):
    name: str
    value: float
    unit: str
    origin: ValueOrigin
    sources: list[SourceRef]
    verified: bool = True  # False when a form value had to stand in for a verified value


class ScreenResult(Model):
    screen_id: str
    name: str
    rule: str
    tariff_section: str
    formula: str  # FR-019: human-readable, recalculable from inputs
    inputs: list[ScreenInput]
    lhs_value: float | None
    limit_value: float | None
    outcome: ScreenOutcome
    note: str | None = None
    # FR-026, aggregate screens only. None with a note when no positive export limit passes.
    export_limit_to_pass_mw: float | None = None
    export_limit_note: str | None = None
    changed_since_previous_phase: bool | None = None  # FR-036


class ScreeningRun(Model):
    screening_capacity_mw: float
    screening_capacity_basis: str  # BR-002 explanation
    results: list[ScreenResult]

    @property
    def any_failed(self) -> bool:
        return any(r.outcome == ScreenOutcome.FAIL for r in self.results)


# --- AG-01 -----------------------------------------------------------------------------------


class StudyPath(StrEnum):
    SUPPLEMENTAL_REVIEW = "supplemental_review"
    EXPORT_LIMITED_OPTION = "export_limited_option"
    FULL_STUDY = "full_study"


class Qualification(Model):
    text: str
    evidence: list[SourceRef]


class StudyPathRecommendation(Model):
    path: StudyPath  # FR-022
    export_limit_mw: float | None = None  # must come from a calculation tool result
    rationale: str
    qualifications: list[Qualification]  # FR-024 and similar caveats
    evidence: list[SourceRef]  # FR-023: every queue record, study report and upgrade relied on


# --- AG-03 -----------------------------------------------------------------------------------


class CureStatus(StrEnum):
    CURED = "cured"
    PARTLY_CURED = "partly_cured"  # BR-012: counts as not cured for the clock
    NOT_CURED = "not_cured"


class CureItem(Model):
    deficiency_id: str
    status: CureStatus
    reasoning: str
    evidence: list[SourceRef]


class NewIssue(Model):
    description: str
    tariff_section: str
    evidence: list[SourceRef]


class CureVerification(Model):
    letter_id: str
    items: list[CureItem]  # FR-032 / FR-033
    new_issues: list[NewIssue]  # FR-034

    @property
    def all_cured(self) -> bool:
        return not self.new_issues and all(i.status == CureStatus.CURED for i in self.items)


# --- letters ---------------------------------------------------------------------------------


LetterType = Literal[
    "deficiency",
    "follow_up_deficiency",
    "completeness_confirmation",
    "screen_result",
]


class CureWindow(Model):
    deficiency_id: str
    window_start: date
    due_date: date
