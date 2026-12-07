"""HTTP API. Router groups follow WBS 5.1 to 5.12.

Every endpoint returns the updated case record (or a read model), so the UI can render findings,
sources, decisions and letters from one shape. Long-running agent calls are synchronous for now;
WBS 5.6 (job IDs and status polling) is a TODO once agents run against a live model.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends

from energize.api.deps import get_workflow
from energize.api.schemas import (
    DemoDateRequest,
    DraftLetterRequest,
    EditLetterRequest,
    OverrideRequest,
    ResetRequest,
    ScreeningRequest,
    UserAction,
)
from energize.domain.case import CaseRecord
from energize.domain.clock import ClockState
from energize.repository.case_store import reset_case
from energize.workflow.orchestrator import ReviewWorkflow

WF = Annotated[ReviewWorkflow, Depends(get_workflow)]

# 5.1 applications, 5.2 phase A workflow ----------------------------------------------------
applications = APIRouter(prefix="/applications", tags=["applications"])


@applications.get("")
def list_applications(wf: WF, as_of: date | None = None) -> list[dict]:
    """Queue and clocks screen (FR-040)."""
    return wf.queue_overview(as_of)


@applications.get("/{application_id}")
def get_case(application_id: str, wf: WF) -> CaseRecord:
    return wf.store.get(application_id)


@applications.post("/{application_id}/phase-a/start")
def start_phase_a(application_id: str, wf: WF) -> CaseRecord:
    return wf.start_phase_a(application_id)


@applications.post("/{application_id}/phase-a/intake")
def run_intake(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_intake(application_id)


@applications.post("/{application_id}/phase-a/extraction")
def run_extraction(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_extraction(application_id)


@applications.post("/{application_id}/phase-a/consistency")
def run_consistency(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_consistency(application_id)


@applications.post("/{application_id}/phase-a/land-rights")
def run_land_rights(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_land_rights(application_id)


# 5.3 / 5.7 decisions ------------------------------------------------------------------------
decisions = APIRouter(prefix="/applications/{application_id}/findings", tags=["decisions"])


@decisions.post("/{finding_id}/approve")
def approve(application_id: str, finding_id: str, body: UserAction, wf: WF) -> CaseRecord:
    return wf.approve(application_id, finding_id, body.user)


@decisions.post("/{finding_id}/override")
def override(application_id: str, finding_id: str, body: OverrideRequest, wf: WF) -> CaseRecord:
    return wf.override(application_id, finding_id, body.user, body.replacement, body.reason)


# 5.4 screening, 5.5 agents ------------------------------------------------------------------
screening = APIRouter(prefix="/applications/{application_id}", tags=["screening"])


@screening.post("/screening")
def run_screening(application_id: str, body: ScreeningRequest, wf: WF) -> CaseRecord:
    return wf.run_screening(
        application_id, project_fault_contribution_ka=body.project_fault_contribution_ka
    )


@screening.post("/study-path")
def run_study_path(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_study_path(application_id)


# 5.8 letters --------------------------------------------------------------------------------
letters = APIRouter(prefix="/applications/{application_id}/letters", tags=["letters"])


@letters.post("")
def draft_letter(application_id: str, body: DraftLetterRequest, wf: WF) -> CaseRecord:
    return wf.draft_letter(application_id, body.letter_type)


@letters.put("/{letter_id}")
def edit_letter(application_id: str, letter_id: str, body: EditLetterRequest, wf: WF) -> CaseRecord:
    return wf.edit_letter(application_id, letter_id, body.body, body.user)


@letters.post("/{letter_id}/issue")
def issue_letter(application_id: str, letter_id: str, body: UserAction, wf: WF) -> CaseRecord:
    """Engineer approval: freezes the letter (FR-030). Nothing is sent anywhere (NFR-011)."""
    return wf.issue_letter(application_id, letter_id, body.user)


# 5.9 resubmission ---------------------------------------------------------------------------
resubmission = APIRouter(prefix="/applications/{application_id}/phase-b", tags=["resubmission"])


@resubmission.post("/receive")
def receive_resubmission(application_id: str, wf: WF) -> CaseRecord:
    return wf.receive_resubmission(application_id)


@resubmission.post("/cure-verification")
def run_cure_verification(application_id: str, wf: WF) -> CaseRecord:
    return wf.run_cure_verification(application_id)


# 5.10 clocks, 5.11 audit --------------------------------------------------------------------
records = APIRouter(prefix="/applications/{application_id}", tags=["clocks and audit"])


@records.get("/clock")
def clock(application_id: str, wf: WF, as_of: date | None = None) -> ClockState:
    return wf.clock_state(application_id, as_of)


@records.get("/audit")
def audit(application_id: str, wf: WF) -> dict:
    case = wf.store.get(application_id)
    return {
        "audit": case.audit,
        "decisions": case.decisions,
        "retrieval_logs": case.retrieval_logs,
        "letters": case.letters,
    }


# 5.12 demo controls -------------------------------------------------------------------------
demo = APIRouter(prefix="/demo", tags=["demo"])


@demo.post("/date")
def set_demo_date(body: DemoDateRequest, wf: WF) -> dict:
    wf.clock.set(body.today)  # type: ignore[attr-defined]
    return {"today": wf.clock.today().isoformat()}


@demo.post("/applications/{application_id}/reset")
def reset(application_id: str, body: ResetRequest, wf: WF) -> CaseRecord:
    """NFR-008: restore the pre-loaded state at the start of either phase."""
    return reset_case(wf.store, wf.repo.data_dir, application_id, body.phase)  # type: ignore[attr-defined]


ROUTERS = [applications, decisions, screening, letters, resubmission, records, demo]
