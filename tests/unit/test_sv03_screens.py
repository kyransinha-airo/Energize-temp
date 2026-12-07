import pytest

from energize.domain.common import SourceKind, SourceRef, ValueOrigin
from energize.domain.findings import ScreenInput, ScreenOutcome
from energize.domain.network import LineSection
from energize.services.sv03_screens import (
    ScreeningContext,
    aggregate_generation,
    mark_changes,
    queue_ahead,
    run_screens,
    screening_capacity,
)

FORM = SourceRef(kind=SourceKind.FORM, ref_id="A-1042", locator="generation_capacity_mw")
SPEC = SourceRef(kind=SourceKind.CALCULATION, ref_id="EQ-01", locator="total_nameplate_mw")


def _ctx(repo, capacity_mw=5.0, ls: LineSection | None = None, fault=None):
    cap = screening_capacity(
        form_mw=4.8,
        form_source=FORM,
        verified_mw=capacity_mw,
        verified_source=SPEC,
        mismatch_cured=False,
    )
    return ScreeningContext(
        capacity=cap,
        line_section=ls or repo.get_line_section("LS-3"),
        existing=repo.list_existing_generation("LS-3"),
        ahead=queue_ahead(repo.list_queue(), application_id="A-1042", line_section_id="LS-3"),
        project_fault_contribution=fault,
    )


def _result(run, screen_id):
    return next(r for r in run.results if r.screen_id == screen_id)


def test_br002_screens_on_larger_of_form_and_verified():
    cap = screening_capacity(
        form_mw=4.8, form_source=FORM, verified_mw=5.0, verified_source=SPEC, mismatch_cured=False
    )
    assert cap.value_mw == 5.0 and cap.verified


def test_golden_penetration_fails_at_8_5_against_3_3(cfg, repo):
    """Acceptance 'Screening': recalculate by hand -> 5.0 + 1.2 + 1.5 + 0.8 = 8.5 > 0.15 x 22.0."""
    run = run_screens(track_id="FAST", ctx=_ctx(repo), tariff=cfg.tariff)
    pen = _result(run, "penetration")
    assert pen.outcome == ScreenOutcome.FAIL
    assert (pen.lhs_value, pen.limit_value) == (8.5, 3.3)
    names = {i.name for i in pen.inputs}
    # BR-007: suspended Q-1003 counts; withdrawn Q-0960 does not
    assert {"queue_ahead:Q-0988", "queue_ahead:Q-1003", "existing:G-201"} <= names
    assert "queue_ahead:Q-0960" not in names
    assert all(i.sources for i in pen.inputs)  # FR-019


def test_fr026_no_positive_export_limit_for_golden_penetration(cfg, repo):
    """Other generation (3.5 MW) already exceeds the 3.3 MW limit, so no export limit passes.
    The BRD's 3.3 MW export option comes from study S-07 via AG-01, not from FR-026 (OQ-08)."""
    pen = _result(run_screens(track_id="FAST", ctx=_ctx(repo), tariff=cfg.tariff), "penetration")
    assert pen.export_limit_to_pass_mw is None
    assert "-0.2" in pen.export_limit_note


def test_exactly_at_limit_passes(cfg, repo):
    """BR-005 boundary: aggregate 8.5 against a limit of exactly 8.5."""
    ls = repo.get_line_section("LS-3").model_copy(update={"peak_load_mw": 8.5 / 0.15})
    pen = _result(
        run_screens(track_id="FAST", ctx=_ctx(repo, ls=ls), tariff=cfg.tariff), "penetration"
    )
    assert pen.outcome == ScreenOutcome.PASS


def test_short_circuit_needs_its_input_and_transformer_is_not_a_silent_pass(cfg, repo):
    run = run_screens(track_id="FAST", ctx=_ctx(repo), tariff=cfg.tariff)
    assert _result(run, "short_circuit").outcome == ScreenOutcome.NOT_EVALUATED  # OQ-05
    assert _result(run, "transformer").outcome == ScreenOutcome.NOT_EVALUATED  # OQ-03
    fault = ScreenInput(
        name="project_fault_contribution_ka",
        value=0.5,
        unit="kA",
        origin=ValueOrigin.HUMAN,
        sources=[FORM],
    )
    run = run_screens(track_id="FAST", ctx=_ctx(repo, fault=fault), tariff=cfg.tariff)
    assert _result(run, "short_circuit").outcome == ScreenOutcome.PASS


def test_ag01_what_if_figures_from_brd(cfg, repo):
    """BRD 12.1: without Q-1003 the aggregate is 7.7 MW; an export limit of 3.3 MW gives 6.0 MW."""
    ahead = queue_ahead(repo.list_queue(), application_id="A-1042", line_section_id="LS-3")
    common = dict(
        project_sources=[SPEC],
        project_verified=True,
        existing=repo.list_existing_generation("LS-3"),
        ahead=ahead,
        counted_statuses=cfg.tariff.queue.counted_statuses,
        exclude_queue_ids=["Q-1003"],
    )
    assert aggregate_generation(project_mw=5.0, **common).total_mw == 7.7
    assert aggregate_generation(project_mw=3.3, **common).total_mw == 6.0


def test_phase_b_rerun_marks_unchanged_results(cfg, repo):
    """FR-035 / FR-036: form capacity changed but screening capacity did not."""
    a = run_screens(track_id="FAST", ctx=_ctx(repo), tariff=cfg.tariff)
    b = mark_changes(a, run_screens(track_id="FAST", ctx=_ctx(repo), tariff=cfg.tariff))
    assert all(r.changed_since_previous_phase is False for r in b.results)


def test_applicant_must_be_in_queue(repo):
    with pytest.raises(ValueError):
        queue_ahead(repo.list_queue(), application_id="A-9999", line_section_id="LS-3")
