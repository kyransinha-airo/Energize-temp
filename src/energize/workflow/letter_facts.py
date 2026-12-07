"""Builds LetterFacts for LLM-02 from accepted findings only (FR-027, FR-028, BRD section 10).

Every value a letter states comes from here, as a token. Dates fixed at issue (letter date, cure
window end) are issue-time tokens, filled when the engineer approves the letter.
"""

from __future__ import annotations

from energize.config import AppConfig
from energize.domain.case import FindingKind, Letter, LetterStatus
from energize.domain.clock import ClockEventType
from energize.domain.common import FindingStatus, SourceRef
from energize.domain.findings import (
    ConsistencyResult,
    CureStatus,
    CureVerification,
    Deficiency,
    DeficiencyKind,
    LetterType,
    ScreeningRun,
    ScreenOutcome,
    StudyPathRecommendation,
    TrackAssignment,
)
from energize.domain.land import LandRightsFinding
from energize.llm.lm02_letters import LetterFacts
from energize.services.calendar import BusinessCalendar
from energize.services.sv05_case_record import CaseRecordService
from energize.workflow.gates import GateClosedError, require_accepted, require_completeness_accepted


def _fmt_sources(refs: list[SourceRef]) -> str:
    parts = []
    for r in refs:
        p = f"{r.ref_id}"
        if r.page:
            p += f" p.{r.page}"
        if r.locator:
            p += f" ({r.locator})"
        parts.append(p)
    return "; ".join(parts)


def deficiency_registry(svc: CaseRecordService) -> dict[str, Deficiency]:
    """All deficiencies ever raised on the case: SV-02's, plus new issues from accepted AG-03
    findings, with deterministic IDs."""
    reg: dict[str, Deficiency] = {}
    comp = svc.latest(FindingKind.COMPLETENESS)
    if comp is not None and svc.is_accepted(comp):
        for d in ConsistencyResult.model_validate(comp.effective_payload).deficiencies:
            reg[d.deficiency_id] = d
    for f in svc.case.findings.values():
        if f.kind != FindingKind.CURE_VERIFICATION or not svc.is_accepted(f):
            continue
        cv = CureVerification.model_validate(f.effective_payload)
        for i, issue in enumerate(cv.new_issues, start=1):
            did = f"DEF-NEW-{f.finding_id}-{i:02d}"
            reg[did] = Deficiency(
                deficiency_id=did,
                kind=DeficiencyKind.NEW_ISSUE,
                description=issue.description,
                tariff_section=issue.tariff_section,
                sources=issue.evidence,
            )
    return reg


def new_issue_ids(finding_id: str, cv: CureVerification) -> list[str]:
    return [f"DEF-NEW-{finding_id}-{i:02d}" for i in range(1, len(cv.new_issues) + 1)]


def latest_issued_deficiency_letter(svc: CaseRecordService) -> Letter:
    issued = [
        letter
        for letter in svc.case.letters.values()
        if letter.status == LetterStatus.ISSUED
        and letter.letter_type in ("deficiency", "follow_up_deficiency")
    ]
    if not issued:
        raise GateClosedError("FR-032", "no issued deficiency letter on this case")
    return issued[-1]


def _base_tokens(svc: CaseRecordService, cfg: AppConfig) -> dict[str, str]:
    return {
        "APPLICATION_ID": svc.case.application_id,
        "CONTACT": cfg.operator.LETTER_CONTACT,
    }


def build_letter_facts(
    letter_type: LetterType, svc: CaseRecordService, cfg: AppConfig, calendar: BusinessCalendar
) -> LetterFacts:
    builders = {
        "deficiency": _deficiency,
        "follow_up_deficiency": _follow_up,
        "completeness_confirmation": _completeness_confirmation,
        "screen_result": _screen_result,
    }
    return builders[letter_type](svc, cfg, calendar)


def _deficiency(svc: CaseRecordService, cfg: AppConfig, calendar: BusinessCalendar) -> LetterFacts:
    comp = require_completeness_accepted(svc)
    result = ConsistencyResult.model_validate(comp.effective_payload)
    if not result.deficiencies:
        raise GateClosedError(
            "BRD 10", "no deficiencies; draft a completeness confirmation instead"
        )
    based_on = [comp.finding_id]

    land_summaries: dict[str, str] = {}
    land = svc.latest(FindingKind.LAND_RIGHTS)
    if land is not None and land.status == FindingStatus.PROPOSED:
        raise GateClosedError("FR-027", f"{land.finding_id} awaits engineer review")
    if land is not None and svc.is_accepted(land):
        based_on.append(land.finding_id)
        for p in LandRightsFinding.model_validate(land.effective_payload).parcels:
            land_summaries[p.parcel_id] = p.summary

    tokens = _base_tokens(svc, cfg) | {"DEF_COUNT": str(len(result.deficiencies))}
    outline = [
        "Application {{APPLICATION_ID}}",
        "Date: {{LETTER_DATE}}",
        "The application is not complete. Resolve the following {{DEF_COUNT}} items by "
        "{{CURE_DUE_DATE}}:",
    ]
    for i, d in enumerate(result.deficiencies, start=1):
        tokens[f"DEF_{i}_DESCRIPTION"] = d.description
        tokens[f"DEF_{i}_TARIFF_SECTION"] = d.tariff_section
        tokens[f"DEF_{i}_SOURCES"] = _fmt_sources(d.sources)
        line = (
            f"{i}. {{{{DEF_{i}_DESCRIPTION}}}} (tariff {{{{DEF_{i}_TARIFF_SECTION}}}}; "
            f"found in {{{{DEF_{i}_SOURCES}}}})"
        )
        if d.parcel_id and d.parcel_id in land_summaries:
            tokens[f"DEF_{i}_LAND_RIGHTS"] = land_summaries[d.parcel_id]
            line += f" Land records: {{{{DEF_{i}_LAND_RIGHTS}}}}"
        outline.append(line)
    outline.append("Contact: {{CONTACT}}")
    return LetterFacts(
        letter_type="deficiency",
        tokens=tokens,
        issue_time_tokens=["LETTER_DATE", "CURE_DUE_DATE"],
        outline=outline,
        based_on_finding_ids=based_on,
        deficiency_ids=[d.deficiency_id for d in result.deficiencies],
    )


def _follow_up(svc: CaseRecordService, cfg: AppConfig, calendar: BusinessCalendar) -> LetterFacts:
    cv_f = require_accepted(svc, FindingKind.CURE_VERIFICATION, "FR-027")
    cv = CureVerification.model_validate(cv_f.effective_payload)
    if cv.all_cured:
        raise GateClosedError(
            "BRD 10", "all items cured; draft a completeness confirmation instead"
        )
    earlier = svc.case.letters[cv.letter_id]
    issued_on = next(
        e.on
        for e in svc.case.clock_events
        if e.type == ClockEventType.LETTER_ISSUED and e.letter_id == earlier.letter_id
    )
    registry = deficiency_registry(svc)
    tokens = _base_tokens(svc, cfg) | {
        "EARLIER_LETTER_ID": earlier.letter_id,
        "EARLIER_LETTER_DATE": issued_on.isoformat(),
        # BR-013: a follow-up letter does not restart the window for earlier items.
        "ORIGINAL_CURE_DUE_DATE": calendar.add_business_days(
            issued_on, cfg.tariff.parameters.CURE_WINDOW_BD
        ).isoformat(),
    }
    outline = [
        "Application {{APPLICATION_ID}}",
        "Date: {{LETTER_DATE}}",
        "This follows our letter {{EARLIER_LETTER_ID}} of {{EARLIER_LETTER_DATE}}. "
        "Status of each item raised:",
    ]
    remaining = 0
    for i, item in enumerate(cv.items, start=1):
        d = registry.get(item.deficiency_id)
        tokens[f"ITEM_{i}_DESCRIPTION"] = d.description if d else item.deficiency_id
        tokens[f"ITEM_{i}_STATUS"] = item.status.value.replace("_", " ")
        tokens[f"ITEM_{i}_REASON"] = item.reasoning
        outline.append(
            f"{i}. {{{{ITEM_{i}_DESCRIPTION}}}}: {{{{ITEM_{i}_STATUS}}}}. {{{{ITEM_{i}_REASON}}}}"
        )
        remaining += item.status != CureStatus.CURED
    tokens["REMAINING_COUNT"] = str(remaining)
    outline.append(
        "{{REMAINING_COUNT}} items remain open and must be resolved by {{ORIGINAL_CURE_DUE_DATE}}."
    )
    issue_time = ["LETTER_DATE"]
    new_ids = new_issue_ids(cv_f.finding_id, cv)
    if new_ids:
        issue_time.append("NEW_ITEMS_DUE_DATE")
        outline.append("New items, each to be resolved by {{NEW_ITEMS_DUE_DATE}}:")
        for i, issue in enumerate(cv.new_issues, start=1):
            tokens[f"NEW_{i}_DESCRIPTION"] = issue.description
            tokens[f"NEW_{i}_TARIFF_SECTION"] = issue.tariff_section
            outline.append(
                f"N{i}. {{{{NEW_{i}_DESCRIPTION}}}} (tariff {{{{NEW_{i}_TARIFF_SECTION}}}})"
            )
    outline.append("Contact: {{CONTACT}}")
    open_ids = [i.deficiency_id for i in cv.items if i.status != CureStatus.CURED]
    return LetterFacts(
        letter_type="follow_up_deficiency",
        tokens=tokens,
        issue_time_tokens=issue_time,
        outline=outline,
        based_on_finding_ids=[cv_f.finding_id],
        deficiency_ids=[*open_ids, *new_ids],
    )


def _completeness_confirmation(
    svc: CaseRecordService, cfg: AppConfig, calendar: BusinessCalendar
) -> LetterFacts:
    comp = require_completeness_accepted(svc)
    based_on = [comp.finding_id]
    cv_f = svc.latest(FindingKind.CURE_VERIFICATION)
    if cv_f is not None:
        cv_f = require_accepted(svc, FindingKind.CURE_VERIFICATION, "FR-027")
        if not CureVerification.model_validate(cv_f.effective_payload).all_cured:
            raise GateClosedError("BR-012", "not every deficiency is cured")
        based_on.append(cv_f.finding_id)
    elif ConsistencyResult.model_validate(comp.effective_payload).deficiencies:
        raise GateClosedError("BRD 10", "open deficiencies; draft a deficiency letter instead")
    track_f = svc.latest(FindingKind.TRACK)
    track = TrackAssignment.model_validate(track_f.effective_payload) if track_f else None
    tokens = _base_tokens(svc, cfg) | {
        "TRACK": track.track_id if track and track.track_id else "to be assigned by the engineer",
        # TODO(OQ-09/BRD 10): "next step and its period" are not defined in the tariff config yet.
        "NEXT_STEP": "technical screening under the assigned review track",
    }
    outline = [
        "Application {{APPLICATION_ID}}",
        "Date: {{LETTER_DATE}}",
        "The application was deemed complete on {{DEEMED_COMPLETE_DATE}} and is assigned to "
        "review track {{TRACK}}.",
        "Next step: {{NEXT_STEP}}.",
        "Contact: {{CONTACT}}",
    ]
    return LetterFacts(
        letter_type="completeness_confirmation",
        tokens=tokens,
        issue_time_tokens=["LETTER_DATE", "DEEMED_COMPLETE_DATE"],
        outline=outline,
        based_on_finding_ids=based_on,
    )


def _screen_result(
    svc: CaseRecordService, cfg: AppConfig, calendar: BusinessCalendar
) -> LetterFacts:
    scr_f = require_accepted(svc, FindingKind.SCREENING, "FR-027")
    run = ScreeningRun.model_validate(scr_f.effective_payload)
    based_on = [scr_f.finding_id]
    tokens = _base_tokens(svc, cfg) | {"SCREENING_CAPACITY": f"{run.screening_capacity_mw} MW"}
    outline = [
        "Application {{APPLICATION_ID}}",
        "Date: {{LETTER_DATE}}",
        "Screens were run at a capacity of {{SCREENING_CAPACITY}}:",
    ]
    for i, r in enumerate(run.results, start=1):
        tokens[f"SCREEN_{i}_NAME"] = r.name
        tokens[f"SCREEN_{i}_OUTCOME"] = r.outcome.value.replace("_", " ")
        tokens[f"SCREEN_{i}_CALCULATION"] = (
            r.formula if r.outcome != ScreenOutcome.NOT_EVALUATED else (r.note or "")
        )
        name, outcome, calc = (
            f"{{{{SCREEN_{i}_{k}}}}}" for k in ("NAME", "OUTCOME", "CALCULATION")
        )
        outline.append(f"{i}. {name}: {outcome} ({calc})")
    if run.any_failed:
        sp_f = require_accepted(svc, FindingKind.STUDY_PATH, "FR-027")
        sp = StudyPathRecommendation.model_validate(sp_f.effective_payload)
        based_on.append(sp_f.finding_id)
        tokens["STUDY_PATH"] = sp.path.value.replace("_", " ")
        tokens["STUDY_RATIONALE"] = sp.rationale
        tokens["STUDY_EVIDENCE"] = _fmt_sources(sp.evidence)
        outline.append("Recommended next step: {{STUDY_PATH}}. {{STUDY_RATIONALE}}")
        if sp.export_limit_mw is not None:
            tokens["STUDY_EXPORT_LIMIT"] = f"{sp.export_limit_mw} MW"
            outline.append("Export-limited option: {{STUDY_EXPORT_LIMIT}}.")
        for j, qual in enumerate(sp.qualifications, start=1):
            tokens[f"QUAL_{j}"] = qual.text
            outline.append(f"Qualification {j}: {{{{QUAL_{j}}}}}")
        outline.append("Evidence: {{STUDY_EVIDENCE}}")
    outline.append("Contact: {{CONTACT}}")
    return LetterFacts(
        letter_type="screen_result",
        tokens=tokens,
        issue_time_tokens=["LETTER_DATE"],
        outline=outline,
        based_on_finding_ids=based_on,
    )
