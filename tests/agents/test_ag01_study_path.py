"""AG-01 rule-based tools and validators on the BRD 12.1 evidence (no real model)."""

from datetime import date

from energize.agents.ag01_study_path import StudyPathContext, StudyPathTools, run_study_path
from energize.agents.framework import AgentRunner
from energize.domain.common import SourceKind, SourceRef
from energize.llm.pinning import PinnedOutputStore
from energize.services.sv03_screens import (
    ScreeningContext,
    queue_ahead,
    run_screens,
    screening_capacity,
)
from energize.settings import LlmMode
from tests.helpers import ScriptedChatModel, fixed_now

SPEC = SourceRef(kind=SourceKind.CALCULATION, ref_id="EQ-01", locator="total_nameplate_mw")
FORM = SourceRef(kind=SourceKind.FORM, ref_id="A-1042")


def _ctx(cfg, repo, line_section_id="LS-3"):
    cap = screening_capacity(
        form_mw=4.8, form_source=FORM, verified_mw=5.0, verified_source=SPEC, mismatch_cured=False
    )
    run = run_screens(
        track_id="FAST",
        tariff=cfg.tariff,
        ctx=ScreeningContext(
            capacity=cap,
            line_section=repo.get_line_section("LS-3"),
            existing=repo.list_existing_generation("LS-3"),
            ahead=queue_ahead(repo.list_queue(), application_id="A-1042", line_section_id="LS-3"),
        ),
    )
    return StudyPathContext(
        application_id="A-1042",
        line_section_id=line_section_id,
        requested_in_service_date=date(2027, 6, 1),
        screening=run,
        screening_finding_id="screening-A-001",
        capacity=cap,
    )


def test_br008_s07_not_applicable_because_q0988_entered_after(cfg, repo, docs):
    tools = StudyPathTools(repo=repo, docs=docs, tariff=cfg.tariff, ctx=_ctx(cfg, repo))
    out = tools.check_study_applicability("S-07")
    assert out["data"]["applicable"] is False
    assert {c["queue_id"] for c in out["data"]["queue_changes_on_or_after_study_date"]} == {
        "Q-0988"
    }


def test_br009_cp55_arrives_after_requested_date(cfg, repo, docs):
    tools = StudyPathTools(repo=repo, docs=docs, tariff=cfg.tariff, ctx=_ctx(cfg, repo))
    assert tools.check_upgrade_timing("CP-55")["data"]["counts_toward_recommendation"] is False


def test_calculation_tool_reproduces_brd_figures(cfg, repo, docs):
    tools = StudyPathTools(repo=repo, docs=docs, tariff=cfg.tariff, ctx=_ctx(cfg, repo))
    without = tools.calculate_aggregate(exclude_queue_ids=["Q-1003"], compare_to_mw=6.0)["data"]
    assert without["aggregate_mw"] == 7.7 and without["at_or_below"] is False
    limited = tools.calculate_aggregate(
        exclude_queue_ids=["Q-1003"], project_mw=3.3, compare_to_mw=6.0
    )["data"]
    assert limited["aggregate_mw"] == 6.0 and limited["at_or_below"] is True


def test_no_study_on_section_means_full_study_without_a_model(cfg, repo, docs, tmp_path):
    """FR-025 / VS-05: decided in code before any model call."""
    runner = AgentRunner(
        model=None,
        mode=LlmMode.LIVE,
        pinned=PinnedOutputStore(tmp_path),
        max_iterations=5,
        timeout_s=10,
        is_enabled=lambda _: True,
        now=fixed_now,
    )
    out = run_study_path(
        runner=runner,
        repo=repo,
        docs=docs,
        tariff=cfg.tariff,
        ctx=_ctx(cfg, repo, line_section_id="LS-9"),
    )
    assert out.status == "completed" and out.finding["path"] == "full_study"


def test_unqualified_reliance_on_non_applicable_study_is_rejected(cfg, repo, docs, tmp_path):
    """FR-024: relying on S-07 without saying it predates Q-0988 fails validation."""
    finding = {
        "path": "supplemental_review",
        "export_limit_mw": 3.3,
        "rationale": "Hosting capacity after CP-55 allows an export-limited option.",
        "qualifications": [],
        "evidence": [
            {"kind": "record", "ref_id": "S-07"},
            {"kind": "record", "ref_id": "CP-55"},
            {"kind": "calculation", "ref_id": "CALC-AG-01-01"},
        ],
    }
    model = ScriptedChatModel(
        script=[
            [("get_failed_screens", {})],
            [("read_study_report", {"study_id": "S-07"})],
            [("check_study_applicability", {"study_id": "S-07"})],
            [("check_upgrade_timing", {"upgrade_id": "CP-55"})],
            [("calculate_aggregate", {"exclude_queue_ids": ["Q-1003"], "project_mw": 3.3})],
            [("submit_study_path_finding", finding)],
        ]
    )
    runner = AgentRunner(
        model=model,
        mode=LlmMode.LIVE,
        pinned=PinnedOutputStore(tmp_path),
        max_iterations=12,
        timeout_s=30,
        is_enabled=lambda _: True,
        now=fixed_now,
    )
    out = run_study_path(
        runner=runner, repo=repo, docs=docs, tariff=cfg.tariff, ctx=_ctx(cfg, repo)
    )
    assert out.status == "invalid_output"
    assert any("FR-024" in e for e in out.validation_errors)
    assert any("BR-009" in e for e in out.validation_errors)
