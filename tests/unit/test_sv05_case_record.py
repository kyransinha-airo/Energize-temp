from datetime import UTC, datetime

import pytest

from energize.domain.case import CaseRecord, FindingKind, Letter
from energize.domain.common import FindingStatus, Phase
from energize.services.sv05_case_record import (
    CaseRecordService,
    DecisionNotAllowed,
    FrozenLetterError,
    OverrideReasonRequired,
)
from tests.helpers import fixed_now


def _svc() -> CaseRecordService:
    return CaseRecordService(CaseRecord(application_id="A-1042"), fixed_now)


def test_override_needs_reason_and_keeps_original():
    """FR-043 / FR-044 / FR-045 / NFR-012."""
    svc = _svc()
    f = svc.add_finding(
        kind=FindingKind.LAND_RIGHTS, capability_id="AG-02", payload={"parcels": []}
    )
    with pytest.raises(OverrideReasonRequired):
        svc.override(f.finding_id, "eng1", replacement={"parcels": [1]}, reason="  ")
    d = svc.override(f.finding_id, "eng1", replacement={"parcels": [1]}, reason="Consent on file")
    assert f.status == FindingStatus.OVERRIDDEN
    assert f.payload == {"parcels": []} and f.effective_payload == {"parcels": [1]}
    assert d.original_payload == {"parcels": []} and d.user == "eng1" and d.at == fixed_now()
    assert svc.case.audit[-1].action == "finding_override"


def test_absent_or_invalid_findings_cannot_be_approved_as_is():
    """NFR-007 / WBS 4.7: complete by hand through an override instead."""
    svc = _svc()
    absent = svc.add_finding(
        kind=FindingKind.STUDY_PATH,
        capability_id="AG-01",
        payload=None,
        absent_reason="AG-01 disabled",
    )
    invalid = svc.add_finding(
        kind=FindingKind.STUDY_PATH,
        capability_id="AG-01",
        payload={},
        validation_errors=["cites X, not retrieved"],
    )
    for f in (absent, invalid):
        with pytest.raises(DecisionNotAllowed):
            svc.approve(f.finding_id, "eng1")


def test_issued_letter_is_frozen():
    """FR-029 / FR-030 / BR-015."""
    svc = _svc()
    svc.add_letter(
        Letter(
            letter_id="L1",
            letter_type="deficiency",
            phase=Phase.A,
            body="draft",
            based_on_finding_ids=[],
            generated_by="test",
            created_at=datetime.now(UTC),
        )
    )
    svc.edit_letter("L1", "edited draft", "eng1")
    svc.issue_letter("L1", "eng1")
    with pytest.raises(FrozenLetterError):
        svc.edit_letter("L1", "changed after issue", "eng1")
    svc.case.letters["L1"].body = "tampered"  # simulate a write that bypasses the service
    assert svc.verify_frozen_letters() == ["L1"]


def test_finding_ids_are_deterministic():
    a, b = _svc(), _svc()
    for svc in (a, b):
        svc.add_finding(kind=FindingKind.TRACK, capability_id="SV-01", payload={"x": 1})
    assert list(a.case.findings) == list(b.case.findings) == ["track-A-001"]
