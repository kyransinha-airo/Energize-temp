"""Case record: findings, decisions, letters, retrieval logs, clock events and audit (SV-05).

The record is append-only in spirit: decisions never delete a finding, overrides keep the
original visible (FR-045), and approved letters are frozen (FR-030, BR-015).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from energize.domain.clock import ClockEvent
from energize.domain.common import FindingStatus, Model, Phase
from energize.domain.findings import LetterType
from energize.domain.workflow import Stage


class FindingKind(StrEnum):
    TRACK = "track"  # SV-01
    CHECKLIST = "checklist"  # SV-01
    EXTRACTION = "extraction"  # LLM-01, one per document
    COMPLETENESS = "completeness"  # SV-02 deficiencies (the A6 completeness finding)
    LAND_RIGHTS = "land_rights"  # AG-02
    SCREENING = "screening"  # SV-03
    STUDY_PATH = "study_path"  # AG-01
    CURE_VERIFICATION = "cure_verification"  # AG-03


class Finding(Model):
    finding_id: str
    kind: FindingKind
    capability_id: str  # SV-01..SV-05, LLM-01, LLM-02, AG-01..AG-03
    phase: Phase
    subject: str | None = None  # e.g. doc_id for one extraction finding per document
    status: FindingStatus = FindingStatus.PROPOSED
    payload: dict[str, Any] | None  # original typed result, serialised (None when ABSENT)
    override_payload: dict[str, Any] | None = None  # engineer's replacement (FR-043)
    absent_reason: str | None = None
    # Output-validation failures (WBS 4.7). A finding with errors cannot be approved as is;
    # the engineer must override it with a reason.
    validation_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)  # informational, shown to the engineer
    supersedes: str | None = None  # earlier finding of the same kind (re-runs, phase B)
    created_at: datetime

    @property
    def effective_payload(self) -> dict[str, Any] | None:
        """What downstream steps use: the override if there is one, else the original."""
        if self.status == FindingStatus.OVERRIDDEN:
            return self.override_payload
        return self.payload


class Decision(Model):
    """An engineer approval or override (FR-042 to FR-045, NFR-012)."""

    decision_id: str
    finding_id: str
    action: Literal["approve", "override"]
    user: str
    at: datetime
    reason: str | None = None  # mandatory for overrides (FR-044)
    original_payload: dict[str, Any] | None = None  # kept beside the override (FR-045)
    replacement_payload: dict[str, Any] | None = None


class LetterStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"  # approved and frozen


class Letter(Model):
    letter_id: str
    letter_type: LetterType
    phase: Phase
    status: LetterStatus = LetterStatus.DRAFT
    # Draft with {{TOKEN}} placeholders as written by LLM-02; body is the rendered text with
    # values inserted from the case record, unchanged (FR-028).
    template_body: str | None = None
    tokens: dict[str, str] = Field(default_factory=dict)
    body: str
    based_on_finding_ids: list[str]  # FR-027: only approved findings
    deficiency_ids: list[str] = []
    generated_by: str  # LLM-02 or "template-fallback" (NFR-007)
    created_at: datetime
    edited_by: str | None = None  # FR-029
    approved_by: str | None = None
    approved_at: datetime | None = None
    content_sha256: str | None = None  # fingerprint of the frozen body (FR-030)
    corrects_letter_id: str | None = None  # BR-015: a correction is a new letter


class RetrievalLogEntry(Model):
    """One tool call by an agent, in order (NFR-004)."""

    seq: int
    capability_id: str
    tool: str
    args: dict[str, Any]
    status: Literal["found", "not_found", "error", "calculated", "submitted"]
    record_ids: list[str] = []
    at: datetime
    detail: str | None = None


class AuditEvent(Model):
    seq: int
    at: datetime
    user: str  # "system" for automated steps
    action: str
    target: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class CaseRecord(Model):
    application_id: str
    phase: Phase = Phase.A
    stage: Stage = Stage.A1_SUBMITTED
    track_id: str | None = None
    findings: dict[str, Finding] = Field(default_factory=dict)
    decisions: list[Decision] = Field(default_factory=list)
    letters: dict[str, Letter] = Field(default_factory=dict)
    retrieval_logs: dict[str, list[RetrievalLogEntry]] = Field(default_factory=dict)
    clock_events: list[ClockEvent] = Field(default_factory=list)
    audit: list[AuditEvent] = Field(default_factory=list)
