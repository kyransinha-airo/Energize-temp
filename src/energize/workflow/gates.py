"""Approval gates. Each raises GateClosedError with the requirement it enforces.

FR-016  no screening before the engineer accepts the completeness finding
FR-027  letters draft only from accepted findings
FR-031 / BR-016 / OBJ-05  no approval letter while land rights are conflicting, unresolved or
        not yet established for a route parcel outside site control; an override lifts it
"""

from __future__ import annotations

from energize.config import TariffConfig
from energize.domain.case import Finding, FindingKind
from energize.domain.common import FindingStatus
from energize.domain.findings import ConsistencyResult
from energize.domain.land import LandRightsFinding
from energize.services.sv05_case_record import CaseRecordService


class GateClosedError(Exception):
    def __init__(self, requirement: str, message: str) -> None:
        super().__init__(f"{requirement}: {message}")
        self.requirement = requirement


def require_accepted(svc: CaseRecordService, kind: FindingKind, requirement: str) -> Finding:
    f = svc.latest(kind)
    if f is None:
        raise GateClosedError(requirement, f"no {kind.value} finding yet")
    if not svc.is_accepted(f):
        raise GateClosedError(
            requirement,
            f"{f.finding_id} is {f.status.value}; the engineer must approve or override it",
        )
    return f


def require_completeness_accepted(svc: CaseRecordService) -> Finding:
    return require_accepted(svc, FindingKind.COMPLETENESS, "FR-016")


def check_approval_letter_allowed(
    svc: CaseRecordService, letter_type: str, tariff: TariffConfig
) -> None:
    if letter_type not in tariff.letters.approval_letter_types:
        return
    completeness = require_completeness_accepted(svc)
    result = ConsistencyResult.model_validate(completeness.effective_payload)
    if not result.uncovered_route_parcels:
        return
    land = svc.latest(FindingKind.LAND_RIGHTS)
    if land is None or land.status == FindingStatus.ABSENT:
        raise GateClosedError(
            "OBJ-05", "route crosses parcels outside site control and no land-rights finding exists"
        )
    if land.status == FindingStatus.OVERRIDDEN:
        return  # BR-016: engineer override with reason lifts the block
    if land.status != FindingStatus.APPROVED:
        raise GateClosedError("FR-031", f"{land.finding_id} is not yet approved")
    if LandRightsFinding.model_validate(land.effective_payload).blocks_approval_letter:
        raise GateClosedError(
            "BR-016",
            "a land-rights finding is conflicting or unresolved; override with a reason to lift",
        )
