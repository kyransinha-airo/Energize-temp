"""Phase A and Phase B workflow (BRD section 5.2). One method per step.

The orchestrator is plain, deterministic Python: it decides when each capability runs, enforces
the approval gates and records everything through SV-05. LangGraph is used only inside the three
agents, where the loop is genuinely open-ended (BRD 5.4).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any, Protocol

from pydantic import BaseModel

from energize.agents.ag01_study_path import StudyPathContext, run_study_path
from energize.agents.ag02_land_rights import LandRightsContext, run_land_rights
from energize.agents.ag03_cure_verification import CureContext, Version, run_cure_verification
from energize.agents.framework import AgentOutcome, AgentRunner
from energize.config import AppConfig
from energize.domain.application import ApplicationForm, Attachment
from energize.domain.case import CaseRecord, Finding, FindingKind, Letter, LetterStatus
from energize.domain.clock import ClockEvent, ClockEventType, ClockState
from energize.domain.common import Phase, SourceKind, SourceRef, ValueOrigin
from energize.domain.findings import (
    Checklist,
    ConsistencyResult,
    CureStatus,
    CureVerification,
    DocumentExtraction,
    LetterType,
    ScreeningRun,
    ScreenInput,
    StudyPathRecommendation,
    TrackAssignment,
)
from energize.domain.land import LandRightsFinding
from energize.domain.workflow import Stage
from energize.llm.lm01_extraction import DocumentExtractor
from energize.llm.lm02_letters import LetterDrafter, render, tokens_in
from energize.repository.base import DocumentStore, ReferenceData
from energize.repository.case_store import CaseStore
from energize.services import sv01_track, sv02_consistency, sv03_screens
from energize.services.sv04_clocks import compute_clock
from energize.services.sv05_case_record import CaseRecordService
from energize.workflow.gates import (
    GateClosedError,
    check_approval_letter_allowed,
    require_completeness_accepted,
)
from energize.workflow.letter_facts import (
    build_letter_facts,
    deficiency_registry,
    latest_issued_deficiency_letter,
    new_issue_ids,
)

PAYLOAD_MODELS: dict[FindingKind, type[BaseModel]] = {
    FindingKind.TRACK: TrackAssignment,
    FindingKind.CHECKLIST: Checklist,
    FindingKind.EXTRACTION: DocumentExtraction,
    FindingKind.COMPLETENESS: ConsistencyResult,
    FindingKind.LAND_RIGHTS: LandRightsFinding,
    FindingKind.SCREENING: ScreeningRun,
    FindingKind.STUDY_PATH: StudyPathRecommendation,
    FindingKind.CURE_VERIFICATION: CureVerification,
}

_REVIEW_STAGE = {
    FindingKind.COMPLETENESS: Stage.A6_COMPLETENESS_REVIEW,
    FindingKind.LAND_RIGHTS: Stage.A6_COMPLETENESS_REVIEW,
    FindingKind.SCREENING: Stage.A12_SCREEN_OUTCOME_REVIEW,
    FindingKind.STUDY_PATH: Stage.A12_SCREEN_OUTCOME_REVIEW,
    FindingKind.CURE_VERIFICATION: Stage.B5_CURE_REVIEW,
}


class Clock(Protocol):
    def today(self) -> date: ...
    def now(self) -> datetime: ...


class SystemClock:
    def today(self) -> date:
        return date.today()

    def now(self) -> datetime:
        return datetime.now(UTC)


class DemoClock:
    """A settable business date for scripted demonstrations (scenario dates, NFR-008)."""

    def __init__(self, today: date) -> None:
        self._today = today

    def set(self, today: date) -> None:
        self._today = today

    def today(self) -> date:
        return self._today

    def now(self) -> datetime:
        return datetime.combine(self._today, time(12, 0), tzinfo=UTC)


@dataclass
class ReviewWorkflow:
    config: AppConfig
    repo: ReferenceData
    docs: DocumentStore
    store: CaseStore
    extractor: DocumentExtractor
    drafter: LetterDrafter
    agents: AgentRunner
    clock: Clock

    # --- plumbing ----------------------------------------------------------------------------

    def _svc(self, application_id: str) -> CaseRecordService:
        return CaseRecordService(self.store.get(application_id), self.clock.now)

    def _save(self, svc: CaseRecordService) -> CaseRecord:
        self.store.save(svc.case)
        return svc.case

    def _form(self, svc: CaseRecordService) -> ApplicationForm:
        if svc.case.phase == Phase.B:
            return self.repo.get_resubmission(svc.case.application_id).revised_form
        return self.repo.get_application(svc.case.application_id)

    @staticmethod
    def _payload(f: Finding, model: type[BaseModel]) -> Any:
        return model.model_validate(f.effective_payload)

    def _record_agent(
        self, svc: CaseRecordService, kind: FindingKind, outcome: AgentOutcome
    ) -> Finding:
        if outcome.retrieval_log:
            svc.record_retrievals(outcome.capability_id, outcome.retrieval_log)
        return svc.add_finding(
            kind=kind,
            capability_id=outcome.capability_id,
            payload=outcome.finding,
            absent_reason=outcome.absent_reason,
            validation_errors=outcome.validation_errors,
        )

    # --- Phase A -----------------------------------------------------------------------------

    def start_phase_a(self, application_id: str) -> CaseRecord:
        """A1: create the case from the application record and start the clock (FR-037)."""
        form = self.repo.get_application(application_id)
        svc = CaseRecordService(CaseRecord(application_id=application_id), self.clock.now)
        svc.add_clock_event(ClockEvent(type=ClockEventType.RECEIVED, on=form.received_date))
        svc.audit("system", "application_received", application_id)
        return self._save(svc)

    def run_intake(self, application_id: str) -> CaseRecord:
        """A2 / SV-01: review track and required-document checklist."""
        svc = self._svc(application_id)
        form = self._form(svc)
        track = sv01_track.assign_track_from_form(form, self.config.tariff)
        svc.add_finding(kind=FindingKind.TRACK, capability_id="SV-01", payload=track)
        if track.track_id is None:
            svc.add_finding(
                kind=FindingKind.CHECKLIST,
                capability_id="SV-01",
                payload=None,
                absent_reason=f"FR-004: {track.reason}",
            )
        else:
            svc.case.track_id = track.track_id
            checklist = sv01_track.build_checklist(form, track.track_id, self.config.tariff)
            svc.add_finding(kind=FindingKind.CHECKLIST, capability_id="SV-01", payload=checklist)
        svc.set_stage(Stage.A2_TRACK_AND_CHECKLIST)
        return self._save(svc)

    def _extract_attachment(
        self, application_id: str, phase: str, att: Attachment
    ) -> tuple[DocumentExtraction | None, str | None, list[str]]:
        cfg = self.config.extraction.document_types.get(att.document_type)
        if cfg is None:
            return None, f"no extraction configured for {att.document_type}", []
        pages = self.docs.read_pages(
            self.repo.application_document_path(application_id, phase, att.file)
        )
        out = self.extractor.extract(
            doc_id=att.doc_id, document_type=att.document_type, pages=pages, cfg=cfg
        )
        return out.extraction, out.absent_reason, out.warnings

    def run_extraction(self, application_id: str) -> CaseRecord:
        """A3 / LLM-01: one extraction per attachment that has configured fields."""
        svc = self._svc(application_id)
        form = self._form(svc)
        for att in form.attachments:
            if att.document_type not in self.config.extraction.document_types:
                continue
            extraction, absent, warnings = self._extract_attachment(application_id, "A", att)
            svc.add_finding(
                kind=FindingKind.EXTRACTION,
                capability_id="LLM-01",
                subject=att.doc_id,
                payload=extraction,
                absent_reason=absent,
                warnings=warnings,
            )
        svc.set_stage(Stage.A3_EXTRACTION)
        return self._save(svc)

    def _extractions_by_type(
        self, svc: CaseRecordService
    ) -> tuple[dict[str, DocumentExtraction], list[str]]:
        out: dict[str, DocumentExtraction] = {}
        warnings: list[str] = []
        subjects = {
            f.subject for f in svc.case.findings.values() if f.kind == FindingKind.EXTRACTION
        }
        for subject in sorted(s for s in subjects if s):
            f = svc.latest(FindingKind.EXTRACTION, subject=subject)
            if f is None or f.effective_payload is None:
                warnings.append(
                    f"No extraction for {subject} ({f.absent_reason if f else 'missing'}); "
                    "check this document by hand (NFR-007)"
                )
                continue
            ex = DocumentExtraction.model_validate(f.effective_payload)
            out[ex.document_type] = ex
        return out, warnings

    def run_consistency(self, application_id: str) -> CaseRecord:
        """A4 / SV-02: deficiencies with tariff citations; re-check the track under BR-002."""
        svc = self._svc(application_id)
        form = self._form(svc)
        checklist_f = svc.latest(FindingKind.CHECKLIST)
        if checklist_f is None or checklist_f.effective_payload is None:
            raise GateClosedError("FR-004", "no checklist: the track must be assigned first")
        checklist = self._payload(checklist_f, Checklist)
        extractions, warnings = self._extractions_by_type(svc)
        result = sv02_consistency.check_consistency(
            form=form,
            checklist=checklist,
            extractions=extractions,
            tariff=self.config.tariff,
            operator=self.config.operator,
        )
        # OQ-07: FR-001 assigns the track from the form, but BR-002 says the track uses the larger
        # of form and verified capacity. Re-run SV-01 and surface any change to the engineer.
        if (
            result.verified_capacity_mw is not None
            and result.verified_capacity_mw > form.generation_capacity_mw
        ):
            retrack = sv01_track.assign_track(
                capacity_mw=result.verified_capacity_mw,
                capacity_source=result.verified_capacity_source,  # type: ignore[arg-type]
                technology=form.technology.value,
                export_mode=form.export_mode.value,
                tariff=self.config.tariff,
            )
            if retrack.track_id != svc.case.track_id:
                warnings.append(
                    f"Track changes under BR-002 with verified capacity: {retrack.reason}"
                )
                svc.add_finding(kind=FindingKind.TRACK, capability_id="SV-01", payload=retrack)
        svc.add_finding(
            kind=FindingKind.COMPLETENESS, capability_id="SV-02", payload=result, warnings=warnings
        )
        svc.set_stage(Stage.A4_CONSISTENCY)
        return self._save(svc)

    def run_land_rights(self, application_id: str) -> CaseRecord:
        """A5 / AG-02: only when the route crosses parcels outside site control (FR-012)."""
        svc = self._svc(application_id)
        comp = svc.latest(FindingKind.COMPLETENESS)
        if comp is None:
            raise GateClosedError("FR-011", "run the consistency check first")
        result = self._payload(comp, ConsistencyResult)
        if not result.uncovered_route_parcels:
            svc.audit("system", "land_rights_not_required", application_id)
            return self._save(svc)
        form = self._form(svc)
        outcome = run_land_rights(
            runner=self.agents,
            repo=self.repo,
            docs=self.docs,
            ctx=LandRightsContext(
                application_id=application_id,
                route_parcels=form.route_parcels,
                uncovered_parcels=result.uncovered_route_parcels,
                route_description=form.route_description,
            ),
        )
        self._record_agent(svc, FindingKind.LAND_RIGHTS, outcome)
        svc.set_stage(Stage.A5_LAND_RIGHTS)
        return self._save(svc)

    # --- engineer decisions (A6, A12, B5) ----------------------------------------------------

    def approve(self, application_id: str, finding_id: str, user: str) -> CaseRecord:
        svc = self._svc(application_id)
        svc.approve(finding_id, user)
        self._after_decision(svc, finding_id)
        return self._save(svc)

    def override(
        self,
        application_id: str,
        finding_id: str,
        user: str,
        replacement: dict[str, Any],
        reason: str,
    ) -> CaseRecord:
        svc = self._svc(application_id)
        model = PAYLOAD_MODELS[svc.get(finding_id).kind]
        clean = model.model_validate(replacement).model_dump(mode="json")  # keep the contract
        svc.override(finding_id, user, replacement=clean, reason=reason)
        self._after_decision(svc, finding_id)
        return self._save(svc)

    def _after_decision(self, svc: CaseRecordService, finding_id: str) -> None:
        stage = _REVIEW_STAGE.get(svc.get(finding_id).kind)
        if stage is not None:
            svc.set_stage(stage)

    # --- letters (A7/A8, B6/B7) --------------------------------------------------------------

    def draft_letter(self, application_id: str, letter_type: LetterType) -> CaseRecord:
        svc = self._svc(application_id)
        check_approval_letter_allowed(svc, letter_type, self.config.tariff)  # BR-016 at draft
        facts = build_letter_facts(letter_type, svc, self.config, self.repo.get_calendar())
        draft = self.drafter.draft(facts)
        letter = Letter(
            letter_id=svc.next_letter_id(),
            letter_type=letter_type,
            phase=svc.case.phase,
            template_body=draft.template_body,
            tokens=facts.tokens,
            body=render(draft.template_body, facts.tokens),
            based_on_finding_ids=facts.based_on_finding_ids,
            deficiency_ids=facts.deficiency_ids,
            generated_by=draft.generated_by,
            created_at=self.clock.now(),
        )
        svc.add_letter(letter)
        if draft.warnings:
            svc.audit("system", "letter_draft_warnings", letter.letter_id, warnings=draft.warnings)
        svc.set_stage(Stage.A7_LETTER_DRAFT if svc.case.phase == Phase.A else Stage.B6_LETTER_DRAFT)
        return self._save(svc)

    def edit_letter(self, application_id: str, letter_id: str, body: str, user: str) -> CaseRecord:
        svc = self._svc(application_id)
        svc.edit_letter(letter_id, body, user)
        return self._save(svc)

    def issue_letter(self, application_id: str, letter_id: str, user: str) -> CaseRecord:
        """A8/B7: engineer approval freezes the letter; then A9/B8 clock updates."""
        svc = self._svc(application_id)
        letter = svc.case.letters[letter_id]
        if letter.status != LetterStatus.DRAFT:
            raise GateClosedError("BR-015", f"{letter_id} is already issued")
        check_approval_letter_allowed(svc, letter.letter_type, self.config.tariff)
        for fid in letter.based_on_finding_ids:  # FR-027 still holds at approval
            if not svc.is_accepted(svc.get(fid)):
                raise GateClosedError("FR-027", f"{fid} is no longer accepted")

        today = self.clock.today()
        cal = self.repo.get_calendar()
        cure_due = cal.add_business_days(today, self.config.tariff.parameters.CURE_WINDOW_BD)
        issue_tokens = {
            "LETTER_DATE": today.isoformat(),
            "CURE_DUE_DATE": cure_due.isoformat(),
            "NEW_ITEMS_DUE_DATE": cure_due.isoformat(),
            "DEEMED_COMPLETE_DATE": today.isoformat(),
        }
        letter.body = render(letter.body, issue_tokens)
        if leftover := tokens_in(letter.body):
            raise GateClosedError("FR-028", f"unfilled placeholders in letter: {sorted(leftover)}")
        letter.tokens = {
            **letter.tokens,
            **{k: v for k, v in issue_tokens.items() if k in tokens_in(letter.template_body or "")},
        }
        svc.issue_letter(letter_id, user)
        self._clock_after_issue(svc, letter, today)
        return self._save(svc)

    def _clock_after_issue(self, svc: CaseRecordService, letter: Letter, today: date) -> None:
        if svc.case.phase == Phase.B:
            self._record_cures(svc)  # B8
        if letter.letter_type == "deficiency":
            svc.add_clock_event(
                ClockEvent(  # A9 / FR-038 / BR-010
                    type=ClockEventType.LETTER_ISSUED,
                    on=today,
                    letter_id=letter.letter_id,
                    opens_cure_window_for=letter.deficiency_ids,
                )
            )
            svc.set_stage(Stage.A9_CLOCK_PAUSED)
        elif letter.letter_type == "follow_up_deficiency":
            cv_f = svc.latest(FindingKind.CURE_VERIFICATION)
            new_ids = (
                new_issue_ids(cv_f.finding_id, self._payload(cv_f, CureVerification))
                if cv_f
                else []
            )
            svc.add_clock_event(
                ClockEvent(  # BR-013: fresh window for new items only
                    type=ClockEventType.LETTER_ISSUED,
                    on=today,
                    letter_id=letter.letter_id,
                    opens_cure_window_for=new_ids,
                )
            )
            svc.set_stage(Stage.B8_CLOCK_UPDATE)
        elif letter.letter_type == "completeness_confirmation":
            svc.add_clock_event(
                ClockEvent(
                    type=ClockEventType.DEEMED_COMPLETE, on=today, letter_id=letter.letter_id
                )
            )
            svc.set_stage(
                Stage.B8_CLOCK_UPDATE if svc.case.phase == Phase.B else Stage.A8_LETTER_APPROVAL
            )
        else:
            svc.set_stage(
                Stage.A8_LETTER_APPROVAL if svc.case.phase == Phase.A else Stage.B7_LETTER_APPROVAL
            )

    def _record_cures(self, svc: CaseRecordService) -> None:
        """B8: cures date from the resubmission (FR-039). Partly cured is not cured (BR-012)."""
        cv_f = svc.latest(FindingKind.CURE_VERIFICATION)
        if cv_f is None or not svc.is_accepted(cv_f):
            return
        if any(
            e.type == ClockEventType.CURES_RECORDED and e.letter_id == cv_f.finding_id
            for e in svc.case.clock_events
        ):
            return
        cv = self._payload(cv_f, CureVerification)
        resub = self.repo.get_resubmission(svc.case.application_id)
        cured = [i.deficiency_id for i in cv.items if i.status == CureStatus.CURED]
        svc.add_clock_event(
            ClockEvent(
                type=ClockEventType.CURES_RECORDED,
                on=resub.received_date,
                letter_id=cv_f.finding_id,
                cures=cured,
            )
        )
        if cv.all_cured:
            svc.add_clock_event(ClockEvent(type=ClockEventType.ALL_CURED, on=resub.received_date))

    # --- screening and study path (A10-A11, B3-B4) -------------------------------------------

    def run_screening(
        self, application_id: str, *, project_fault_contribution_ka: float | None = None
    ) -> CaseRecord:
        """A10 / B3 / SV-03. Blocked until completeness is accepted (FR-016)."""
        svc = self._svc(application_id)
        comp = require_completeness_accepted(svc)
        if svc.case.track_id is None:
            raise GateClosedError("FR-018", "no review track assigned")
        result = self._payload(comp, ConsistencyResult)
        form = self._form(svc)
        mismatch_cured = False
        if svc.case.phase == Phase.B:
            cv_f = svc.latest(FindingKind.CURE_VERIFICATION)
            if cv_f is not None and svc.is_accepted(cv_f):
                cv = self._payload(cv_f, CureVerification)
                capacity_defs = {
                    f"DEF-MISMATCH-{r.id}"
                    for r in self.config.tariff.consistency_rules
                    if r.document_field == sv02_consistency.VERIFIED_CAPACITY_FIELD
                }
                mismatch_cured = any(
                    i.deficiency_id in capacity_defs and i.status == CureStatus.CURED
                    for i in cv.items
                )
        capacity = sv03_screens.screening_capacity(
            form_mw=form.generation_capacity_mw,
            form_source=SourceRef(
                kind=SourceKind.FORM,
                ref_id=application_id,
                locator=f"generation_capacity_mw (phase {svc.case.phase.value})",
            ),
            verified_mw=result.verified_capacity_mw,
            verified_source=result.verified_capacity_source,
            mismatch_cured=mismatch_cured,
        )
        ctx = sv03_screens.ScreeningContext(
            capacity=capacity,
            line_section=self.repo.get_line_section(form.line_section_id),
            existing=self.repo.list_existing_generation(form.line_section_id),
            ahead=sv03_screens.queue_ahead(
                self.repo.list_queue(),
                application_id=application_id,
                line_section_id=form.line_section_id,
            ),
            project_fault_contribution=None
            if project_fault_contribution_ka is None
            else ScreenInput(
                name="project_fault_contribution_ka",
                value=project_fault_contribution_ka,
                unit="kA",
                origin=ValueOrigin.HUMAN,
                sources=[
                    SourceRef(
                        kind=SourceKind.FORM,
                        ref_id=application_id,
                        locator="engineer-entered (OQ-05)",
                    )
                ],
            ),
        )
        run = sv03_screens.run_screens(
            track_id=svc.case.track_id, ctx=ctx, tariff=self.config.tariff
        )
        if svc.case.phase == Phase.B:  # FR-035 / FR-036
            prev = svc.latest(FindingKind.SCREENING, phase=Phase.A)
            if prev is not None:
                run = sv03_screens.mark_changes(self._payload(prev, ScreeningRun), run)
        svc.add_finding(kind=FindingKind.SCREENING, capability_id="SV-03", payload=run)
        svc.set_stage(Stage.A10_SCREENING if svc.case.phase == Phase.A else Stage.B3_RESCREEN)
        return self._save(svc)

    def run_study_path(self, application_id: str) -> CaseRecord:
        """A11 / B4 / AG-01: only when a screen failed (FR-021); in phase B only when a result
        changed."""
        svc = self._svc(application_id)
        scr_f = svc.latest(FindingKind.SCREENING)
        if scr_f is None:
            raise GateClosedError("FR-021", "run screening first")
        run = self._payload(scr_f, ScreeningRun)
        if not run.any_failed:
            svc.audit("system", "study_path_not_required", application_id)
            return self._save(svc)
        if svc.case.phase == Phase.B and not any(
            r.changed_since_previous_phase for r in run.results
        ):
            svc.audit(
                "system", "study_path_unchanged", application_id, reason="no screen result changed"
            )
            return self._save(svc)
        form = self._form(svc)
        comp = self._payload(require_completeness_accepted(svc), ConsistencyResult)
        capacity = sv03_screens.ScreeningCapacity(
            value_mw=run.screening_capacity_mw,
            basis=run.screening_capacity_basis,
            sources=[comp.verified_capacity_source] if comp.verified_capacity_source else [],
            verified=comp.verified_capacity_mw is not None,
        )
        outcome = run_study_path(
            runner=self.agents,
            repo=self.repo,
            docs=self.docs,
            tariff=self.config.tariff,
            ctx=StudyPathContext(
                application_id=application_id,
                line_section_id=form.line_section_id,
                requested_in_service_date=form.requested_in_service_date,
                screening=run,
                screening_finding_id=scr_f.finding_id,
                capacity=capacity,
            ),
        )
        self._record_agent(svc, FindingKind.STUDY_PATH, outcome)
        svc.set_stage(
            Stage.A11_STUDY_PATH if svc.case.phase == Phase.A else Stage.B4_STUDY_PATH_RERUN
        )
        return self._save(svc)

    # --- Phase B -----------------------------------------------------------------------------

    def receive_resubmission(self, application_id: str) -> CaseRecord:
        """B1: load the response package and switch the case to phase B."""
        svc = self._svc(application_id)
        resub = self.repo.get_resubmission(application_id)
        letter = svc.case.letters.get(resub.responds_to_letter_id)
        if letter is None or letter.status != LetterStatus.ISSUED:
            raise GateClosedError(
                "FR-032", f"{resub.responds_to_letter_id} is not an issued letter"
            )
        svc.case.phase = Phase.B
        svc.add_clock_event(
            ClockEvent(
                type=ClockEventType.RESUBMISSION_RECEIVED,
                on=resub.received_date,
                letter_id=letter.letter_id,
            )
        )
        svc.set_stage(Stage.B1_RESUBMITTED)
        return self._save(svc)

    def run_cure_verification(self, application_id: str) -> CaseRecord:
        """B2 / AG-03."""
        svc = self._svc(application_id)
        letter = latest_issued_deficiency_letter(svc)
        registry = deficiency_registry(svc)
        resub = self.repo.get_resubmission(application_id)
        original = self.repo.get_application(application_id)
        cache: dict[tuple[str, str], DocumentExtraction | None] = {}

        def extract(document_type: str, version: Version) -> DocumentExtraction | None:
            key = (document_type, version)
            if key not in cache:
                atts = original.attachments if version == "original" else resub.attachments
                att = next((a for a in atts if a.document_type == document_type), None)
                phase = "A" if version == "original" else "B"
                cache[key] = (
                    None if att is None else self._extract_attachment(application_id, phase, att)[0]
                )
            return cache[key]

        outcome = run_cure_verification(
            runner=self.agents,
            repo=self.repo,
            docs=self.docs,
            extract=extract,
            ctx=CureContext(
                application_id=application_id,
                letter=letter,
                deficiencies=[registry[d] for d in letter.deficiency_ids if d in registry],
                original_form=original,
                revised_form=resub.revised_form,
                original_attachments=original.attachments,
                resubmitted_attachments=resub.attachments,
            ),
        )
        self._record_agent(svc, FindingKind.CURE_VERIFICATION, outcome)
        svc.set_stage(Stage.B2_CURE_VERIFICATION)
        return self._save(svc)

    # --- clocks and queue ---------------------------------------------------------------------

    def clock_state(self, application_id: str, as_of: date | None = None) -> ClockState:
        case = self.store.get(application_id)
        received = next(e.on for e in case.clock_events if e.type == ClockEventType.RECEIVED)
        return compute_clock(
            received=received,
            events=case.clock_events,
            as_of=as_of or self.clock.today(),
            calendar=self.repo.get_calendar(),
            tariff=self.config.tariff,
            operator=self.config.operator,
        )

    def queue_overview(self, as_of: date | None = None) -> list[dict[str, Any]]:
        """FR-040: every open application with clock state, days remaining and alert tier."""
        rows = []
        for app_id in self.store.list_ids():
            case = self.store.get(app_id)
            state = self.clock_state(app_id, as_of)
            rows.append(
                {
                    "application_id": app_id,
                    "phase": case.phase,
                    "stage": case.stage,
                    "track_id": case.track_id,
                    "clock_status": state.status,
                    "review_days_remaining": state.review_days_remaining,
                    "alert_tier": state.alert_tier,
                    "alert_basis": state.alert_basis,
                    "deemed_withdrawal_review": state.deemed_withdrawal_review,
                }
            )
        return rows
