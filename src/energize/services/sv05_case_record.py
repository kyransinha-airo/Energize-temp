"""SV-05 Case record and audit (FR-030, FR-036, FR-042 to FR-045, BR-015, NFR-004, NFR-012).

All mutations of a CaseRecord go through CaseRecordService, so every approval, override, letter
change and retrieval log is audited with user and time.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from energize.domain.case import (
    AuditEvent,
    CaseRecord,
    Decision,
    Finding,
    FindingKind,
    Letter,
    LetterStatus,
    RetrievalLogEntry,
)
from energize.domain.clock import ClockEvent
from energize.domain.common import FindingStatus, Phase

SYSTEM_USER = "system"


class CaseRecordError(Exception):
    pass


class FrozenLetterError(CaseRecordError):
    """BR-015: an issued letter is never changed; a correction is a new letter."""


class OverrideReasonRequired(CaseRecordError):
    """FR-044."""


class DecisionNotAllowed(CaseRecordError):
    pass


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CaseRecordService:
    def __init__(self, case: CaseRecord, now: Callable[[], datetime] = _utcnow) -> None:
        self.case = case
        self._now = now

    # --- audit -------------------------------------------------------------------------------

    def audit(self, user: str, action: str, target: str | None = None, **detail: Any) -> None:
        self.case.audit.append(
            AuditEvent(
                seq=len(self.case.audit) + 1,
                at=self._now(),
                user=user,
                action=action,
                target=target,
                detail=detail,
            )
        )

    # --- findings ----------------------------------------------------------------------------

    def add_finding(
        self,
        *,
        kind: FindingKind,
        capability_id: str,
        payload: BaseModel | dict[str, Any] | None,
        subject: str | None = None,
        absent_reason: str | None = None,
        validation_errors: list[str] | None = None,
        warnings: list[str] | None = None,
    ) -> Finding:
        """Record a proposed finding (or an ABSENT one when the capability is off or failed)."""
        prior = self.latest(kind, subject=subject)
        n = sum(1 for f in self.case.findings.values() if f.kind == kind) + 1
        finding_id = f"{kind.value}-{self.case.phase.value}-{n:03d}"
        data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        finding = Finding(
            finding_id=finding_id,
            kind=kind,
            capability_id=capability_id,
            phase=self.case.phase,
            subject=subject,
            status=FindingStatus.ABSENT if data is None else FindingStatus.PROPOSED,
            payload=data,
            absent_reason=absent_reason,
            validation_errors=validation_errors or [],
            warnings=warnings or [],
            supersedes=prior.finding_id if prior else None,
            created_at=self._now(),
        )
        self.case.findings[finding_id] = finding
        self.audit(
            SYSTEM_USER,
            "finding_proposed" if data is not None else "finding_absent",
            finding_id,
            capability=capability_id,
            reason=absent_reason,
        )
        return finding

    def latest(
        self, kind: FindingKind, *, subject: str | None = None, phase: Phase | None = None
    ) -> Finding | None:
        matches = [
            f
            for f in self.case.findings.values()
            if f.kind == kind
            and (subject is None or f.subject == subject)
            and (phase is None or f.phase == phase)
        ]
        return matches[-1] if matches else None

    def get(self, finding_id: str) -> Finding:
        try:
            return self.case.findings[finding_id]
        except KeyError as exc:
            raise KeyError(f"finding {finding_id} not found") from exc

    @staticmethod
    def is_accepted(finding: Finding | None) -> bool:
        return finding is not None and finding.status in (
            FindingStatus.APPROVED,
            FindingStatus.OVERRIDDEN,
        )

    def approve(self, finding_id: str, user: str) -> Decision:
        f = self.get(finding_id)
        if f.status == FindingStatus.ABSENT:
            raise DecisionNotAllowed(
                f"{finding_id} is absent ({f.absent_reason}); complete it by hand with an override"
            )
        if f.validation_errors:
            raise DecisionNotAllowed(
                f"{finding_id} failed output validation; override with a reason instead"
            )
        if f.status != FindingStatus.PROPOSED:
            raise DecisionNotAllowed(f"{finding_id} is already {f.status.value}")
        f.status = FindingStatus.APPROVED
        return self._decide(f, "approve", user, reason=None, replacement=None)

    def override(
        self, finding_id: str, user: str, *, replacement: dict[str, Any], reason: str
    ) -> Decision:
        """FR-043/044/045: replace a finding with a recorded reason; the original stays visible."""
        if not reason or not reason.strip():
            raise OverrideReasonRequired("an override needs a reason (FR-044)")
        f = self.get(finding_id)
        f.status = FindingStatus.OVERRIDDEN
        f.override_payload = replacement
        return self._decide(f, "override", user, reason=reason.strip(), replacement=replacement)

    def _decide(
        self,
        f: Finding,
        action: str,
        user: str,
        *,
        reason: str | None,
        replacement: dict[str, Any] | None,
    ) -> Decision:
        d = Decision(
            decision_id=f"DEC-{len(self.case.decisions) + 1:04d}",
            finding_id=f.finding_id,
            action=action,  # type: ignore[arg-type]
            user=user,
            at=self._now(),
            reason=reason,
            original_payload=f.payload,
            replacement_payload=replacement,
        )
        self.case.decisions.append(d)
        self.audit(user, f"finding_{action}", f.finding_id, reason=reason)
        return d

    # --- letters -----------------------------------------------------------------------------

    def add_letter(self, letter: Letter) -> Letter:
        if letter.letter_id in self.case.letters:
            raise CaseRecordError(f"letter {letter.letter_id} already exists")
        self.case.letters[letter.letter_id] = letter
        self.audit(
            SYSTEM_USER, "letter_drafted", letter.letter_id, generated_by=letter.generated_by
        )
        return letter

    def next_letter_id(self) -> str:
        return f"LTR-{self.case.application_id}-{len(self.case.letters) + 1:02d}"

    def edit_letter(self, letter_id: str, body: str, user: str) -> Letter:
        """FR-029: the engineer may edit a draft before approval."""
        letter = self.case.letters[letter_id]
        if letter.status != LetterStatus.DRAFT:
            raise FrozenLetterError(f"{letter_id} is issued and frozen (BR-015)")
        letter.body = body
        letter.edited_by = user
        self.audit(user, "letter_edited", letter_id)
        return letter

    def issue_letter(self, letter_id: str, user: str) -> Letter:
        """FR-030: approval freezes the letter; its fingerprint detects any later change."""
        letter = self.case.letters[letter_id]
        if letter.status != LetterStatus.DRAFT:
            raise FrozenLetterError(f"{letter_id} is already issued")
        letter.status = LetterStatus.ISSUED
        letter.approved_by = user
        letter.approved_at = self._now()
        letter.content_sha256 = _sha256(letter.body)
        self.audit(user, "letter_issued", letter_id, sha256=letter.content_sha256)
        return letter

    def verify_frozen_letters(self) -> list[str]:
        """Return IDs of issued letters whose body no longer matches the frozen fingerprint."""
        return [
            lid
            for lid, letter in self.case.letters.items()
            if letter.status == LetterStatus.ISSUED
            and letter.content_sha256 != _sha256(letter.body)
        ]

    # --- retrieval logs, clock events, stage -------------------------------------------------

    def record_retrievals(self, capability_id: str, entries: list[RetrievalLogEntry]) -> None:
        """NFR-004: keep each agent's retrievals in order, per run."""
        self.case.retrieval_logs.setdefault(capability_id, []).extend(entries)
        self.audit(SYSTEM_USER, "retrievals_recorded", capability_id, count=len(entries))

    def add_clock_event(self, event: ClockEvent, user: str = SYSTEM_USER) -> None:
        self.case.clock_events.append(event)
        self.audit(user, "clock_event", event.type.value, on=event.on.isoformat())

    def set_stage(self, stage: Any) -> None:
        self.case.stage = stage
        self.audit(SYSTEM_USER, "stage", stage.value)
