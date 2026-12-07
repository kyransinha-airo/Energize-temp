"""End-to-end golden scenario (BRD 12.1) through the workflow, with all three agents disabled and
the engineer completing their findings by hand. This exercises the gates, letters, clock and
audit trail exactly as the acceptance criteria describe, without any model.

Dates (invented, BRD gives none): received Mon 2026-03-02; letter issued Tue 2026-03-10 (day 6);
resubmission Thu 2026-03-26 (day 12 of the cure window).
"""

from datetime import date

import pytest

from energize.agents.framework import AgentRunner
from energize.domain.case import FindingKind, LetterStatus
from energize.domain.clock import ClockStatus
from energize.domain.common import FindingStatus, Phase
from energize.domain.findings import DocumentExtraction, ExtractedValue
from energize.llm.lm01_extraction import ExtractionOutcome
from energize.llm.lm02_letters import LetterDrafter
from energize.llm.pinning import PinnedOutputStore
from energize.repository.case_store import InMemoryCaseStore, reset_case, seed_path
from energize.services.sv05_case_record import CaseRecordService, DecisionNotAllowed
from energize.settings import LlmMode
from energize.workflow.gates import GateClosedError, check_approval_letter_allowed
from energize.workflow.orchestrator import DemoClock, ReviewWorkflow
from tests.helpers import golden_extractions

APP = "A-1042"
ENG = "engineer.demo"


class FakeExtractor:
    """Stands in for LLM-01 with the values the golden documents state."""

    def __init__(self, cfg):
        self.by_doc = {ex.doc_id: ex for ex in golden_extractions(cfg).values()}
        self.by_doc["PS-01"] = DocumentExtraction(
            doc_id="PS-01",
            document_type="protection_settings",
            values=[
                ExtractedValue(
                    doc_id="PS-01",
                    document_type="protection_settings",
                    field="relay_model",
                    value="R-40",
                    found=True,
                    page=1,
                    quote="relay R-40",
                )
            ],
        )

    def extract(self, *, doc_id, document_type, pages, cfg):
        return ExtractionOutcome(self.by_doc.get(doc_id))


@pytest.fixture
def wf(cfg, repo, docs, tmp_path):
    clock = DemoClock(date(2026, 3, 2))
    pinned = PinnedOutputStore(tmp_path)
    return ReviewWorkflow(
        config=cfg,
        repo=repo,
        docs=docs,
        store=InMemoryCaseStore(),
        extractor=FakeExtractor(cfg),
        drafter=LetterDrafter(model=None, mode=LlmMode.LIVE, pinned=pinned),
        agents=AgentRunner(
            model=None,
            mode=LlmMode.LIVE,
            pinned=pinned,
            max_iterations=5,
            timeout_s=10,
            is_enabled=lambda c: c not in {"AG-01", "AG-02", "AG-03"},
            now=clock.now,
        ),
        clock=clock,
    )


def _latest(case, kind):
    return [f for f in case.findings.values() if f.kind == kind][-1]


def _run_phase_a(wf):
    wf.start_phase_a(APP)
    wf.run_intake(APP)
    wf.run_extraction(APP)
    wf.run_consistency(APP)
    return wf.run_land_rights(APP)


def test_phase_a_and_b(wf):
    case = _run_phase_a(wf)
    comp = _latest(case, FindingKind.COMPLETENESS)
    assert len(comp.payload["deficiencies"]) == 3
    land = _latest(case, FindingKind.LAND_RIGHTS)
    assert land.status == FindingStatus.ABSENT  # NFR-006: AG-02 disabled, finding stated absent

    # Approval gate: no screening before completeness is accepted (FR-016)
    with pytest.raises(GateClosedError, match="FR-016"):
        wf.run_screening(APP)
    wf.approve(APP, comp.finding_id, ENG)

    # Deficiency letter: drafted from approved findings, dates filled at issue (A7-A9)
    case = wf.draft_letter(APP, "deficiency")
    letter = case.letters["LTR-A-1042-01"]
    assert "{{LETTER_DATE}}" in letter.body and "TS-2.4" in letter.body
    wf.clock.set(date(2026, 3, 10))
    case = wf.issue_letter(APP, letter.letter_id, ENG)
    issued = case.letters[letter.letter_id]
    assert issued.status == LetterStatus.ISSUED and "2026-03-31" in issued.body
    state = wf.clock_state(APP)
    assert state.status == ClockStatus.PAUSED and state.review_day_number == 6

    # Screening on verified values (A10): penetration 8.5 > 3.3
    case = wf.run_screening(APP)
    pen = next(
        r
        for r in _latest(case, FindingKind.SCREENING).payload["results"]
        if r["screen_id"] == "penetration"
    )
    assert (pen["outcome"], pen["lhs_value"], pen["limit_value"]) == ("fail", 8.5, 3.3)

    # AG-01 disabled: absent finding cannot be approved; engineer completes it by hand (NFR-007)
    case = wf.run_study_path(APP)
    sp = _latest(case, FindingKind.STUDY_PATH)
    with pytest.raises(DecisionNotAllowed):
        wf.approve(APP, sp.finding_id, ENG)
    wf.override(
        APP,
        sp.finding_id,
        ENG,
        reason="Completed by hand while AG-01 is off",
        replacement={
            "path": "supplemental_review",
            "export_limit_mw": 3.3,
            "rationale": "Engineer assessment.",
            "qualifications": [],
            "evidence": [{"kind": "record", "ref_id": "S-07"}],
        },
    )
    wf.approve(APP, _latest(wf.store.get(APP), FindingKind.SCREENING).finding_id, ENG)

    # OBJ-05 / BR-016: no approval letter while land rights are not established
    with pytest.raises(GateClosedError, match="OBJ-05"):
        wf.draft_letter(APP, "screen_result")

    # ---- Phase B ----
    wf.clock.set(date(2026, 3, 26))
    case = wf.receive_resubmission(APP)
    assert case.phase == Phase.B
    case = wf.run_cure_verification(APP)
    cv = _latest(case, FindingKind.CURE_VERIFICATION)
    assert cv.status == FindingStatus.ABSENT
    ev = [{"kind": "document", "ref_id": "PS-01"}]
    wf.override(
        APP,
        cv.finding_id,
        ENG,
        reason="Reviewed by hand",
        replacement={
            "letter_id": "LTR-A-1042-01",
            "items": [
                {
                    "deficiency_id": "DEF-MISMATCH-CR-CAPACITY",
                    "status": "cured",
                    "reasoning": "Form now states 5.0 MW.",
                    "evidence": ev,
                },
                {
                    "deficiency_id": "DEF-MISSING-protection_settings",
                    "status": "partly_cured",
                    "reasoning": "Settings are for relay R-40; diagram shows R-60.",
                    "evidence": ev,
                },
                {
                    "deficiency_id": "DEF-SITECTL-P-18",
                    "status": "not_cured",
                    "reasoning": "Pipeline consent letter is unsigned.",
                    "evidence": ev,
                },
            ],
            "new_issues": [],
        },
    )

    # B3: form capacity changed, screening capacity did not -> results unchanged and marked
    case = wf.run_screening(APP)
    scr_b = _latest(case, FindingKind.SCREENING)
    assert scr_b.phase == Phase.B and scr_b.payload["screening_capacity_mw"] == 5.0
    assert all(r["changed_since_previous_phase"] is False for r in scr_b.payload["results"])
    case = wf.run_study_path(APP)  # B4 skipped: no screen result changed
    assert case.audit[-1].action == "study_path_unchanged"

    # B6-B8: follow-up letter with two remaining items; clock stays paused at day 6
    case = wf.draft_letter(APP, "follow_up_deficiency")
    follow = [lt for lt in case.letters.values() if lt.letter_type == "follow_up_deficiency"][-1]
    assert follow.tokens["REMAINING_COUNT"] == "2"
    wf.clock.set(date(2026, 3, 27))
    wf.issue_letter(APP, follow.letter_id, ENG)
    state = wf.clock_state(APP)
    assert state.status == ClockStatus.PAUSED and state.review_day_number == 6
    assert sorted(w.deficiency_id for w in state.cure_windows) == [
        "DEF-MISSING-protection_settings",
        "DEF-SITECTL-P-18",
    ]
    assert {w.due_date for w in state.cure_windows} == {date(2026, 3, 31)}  # BR-013


def test_rows_on_queue_screen(wf):
    """FR-040: the queue screen shows clock state and alert tier per application."""
    _run_phase_a(wf)
    rows = wf.queue_overview(as_of=date(2026, 3, 5))
    assert rows[0]["application_id"] == APP and rows[0]["clock_status"] == "running"


def test_override_lifts_land_rights_block(wf, cfg):
    """BR-016 boundary: engineer override with reason lifts the block on approval letters."""
    case = _run_phase_a(wf)
    wf.approve(APP, _latest(case, FindingKind.COMPLETENESS).finding_id, ENG)
    land = _latest(wf.store.get(APP), FindingKind.LAND_RIGHTS)
    wf.override(
        APP,
        land.finding_id,
        ENG,
        reason="Consent confirmed with easement holder",
        replacement={"parcels": []},
    )

    check_approval_letter_allowed(CaseRecordService(wf.store.get(APP)), "screen_result", cfg.tariff)


def test_approved_conflicting_land_rights_block_approval_letters(wf, cfg):
    """BR-016: an approved finding with a conflicting or unresolved right blocks the letter."""
    case = _run_phase_a(wf)
    svc = CaseRecordService(case)
    svc.approve(_latest(case, FindingKind.COMPLETENESS).finding_id, ENG)
    right = {
        "right_id": "INS-5520",
        "classification": "conflicting",
        "reasoning": "Inside strip.",
        "evidence": [{"kind": "record", "ref_id": "INS-5520"}],
    }
    land = svc.add_finding(
        kind=FindingKind.LAND_RIGHTS,
        capability_id="AG-02",
        payload={
            "parcels": [
                {"parcel_id": "P-18", "chain": [], "rights": [right], "summary": "Conflict."}
            ]
        },
    )
    svc.approve(land.finding_id, ENG)
    with pytest.raises(GateClosedError, match="BR-016"):
        check_approval_letter_allowed(svc, "completeness_confirmation", cfg.tariff)
    check_approval_letter_allowed(svc, "deficiency", cfg.tariff)  # deficiency letters still allowed


def test_phase_b_starts_from_preloaded_state(wf, tmp_path):
    """NFR-008: reset to a saved snapshot and continue from there."""
    case = _run_phase_a(wf)
    path = seed_path(tmp_path, APP, Phase.B)
    path.parent.mkdir(parents=True)
    path.write_text(case.model_dump_json())
    wf.start_phase_a(APP)  # overwrite the live case
    restored = reset_case(wf.store, tmp_path, APP, Phase.B)
    assert restored == case and wf.store.get(APP) == case


def test_repeat_runs_give_identical_calculated_results(cfg, repo, docs, tmp_path):
    """NFR-001: track, consistency, screens and clocks are identical across runs."""
    results = []
    for i in range(3):
        clock = DemoClock(date(2026, 3, 2))
        pinned = PinnedOutputStore(tmp_path / str(i))
        w = ReviewWorkflow(
            config=cfg,
            repo=repo,
            docs=docs,
            store=InMemoryCaseStore(),
            extractor=FakeExtractor(cfg),
            drafter=LetterDrafter(model=None, mode=LlmMode.LIVE, pinned=pinned),
            agents=AgentRunner(
                model=None,
                mode=LlmMode.LIVE,
                pinned=pinned,
                max_iterations=5,
                timeout_s=10,
                is_enabled=lambda c: False,
                now=clock.now,
            ),
            clock=clock,
        )
        case = _run_phase_a(w)
        w.approve(APP, _latest(case, FindingKind.COMPLETENESS).finding_id, ENG)
        case = w.run_screening(APP)
        results.append(
            [
                (f.kind, f.payload)
                for f in case.findings.values()
                if f.kind in (FindingKind.TRACK, FindingKind.COMPLETENESS, FindingKind.SCREENING)
            ]
        )
    assert results[0] == results[1] == results[2]
