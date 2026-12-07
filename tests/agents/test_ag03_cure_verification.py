"""AG-03 tools and validator on the BRD 12.1 phase B evidence (no real model)."""

from datetime import UTC, datetime

from energize.agents.ag03_cure_verification import CureContext, CureTools, _validators
from energize.agents.framework import RetrievalRecorder
from energize.domain.case import Letter
from energize.domain.common import Phase
from energize.domain.findings import CureItem, CureStatus, CureVerification, Deficiency
from tests.workflow.test_golden_scenario import FakeExtractor

DEFS = ["DEF-MISMATCH-CR-CAPACITY", "DEF-MISSING-protection_settings", "DEF-SITECTL-P-18"]


def _ctx(repo):
    original = repo.get_application("A-1042")
    resub = repo.get_resubmission("A-1042")
    letter = Letter(
        letter_id="LTR-A-1042-01",
        letter_type="deficiency",
        phase=Phase.A,
        body="issued",
        based_on_finding_ids=[],
        generated_by="test",
        created_at=datetime(2026, 3, 10, tzinfo=UTC),
        deficiency_ids=DEFS,
    )
    defs = [
        Deficiency(
            deficiency_id=d,
            kind="missing_document",
            description=d,
            tariff_section="TS-2.4",
            sources=[],
        )
        for d in DEFS
    ]
    return CureContext(
        application_id="A-1042",
        letter=letter,
        deficiencies=defs,
        original_form=original,
        revised_form=resub.revised_form,
        original_attachments=original.attachments,
        resubmitted_attachments=resub.attachments,
    )


def _tools(cfg, repo, docs):
    fake = FakeExtractor(cfg)
    original = {a.document_type: a.doc_id for a in repo.get_application("A-1042").attachments}
    resub = {a.document_type: a.doc_id for a in repo.get_resubmission("A-1042").attachments}

    def extract(doc_type, version):
        doc_id = (original if version == "original" else resub).get(doc_type)
        return fake.by_doc.get(doc_id) if doc_id else None

    return CureTools(repo=repo, docs=docs, ctx=_ctx(repo), extract=extract)


def test_relay_model_comparison_finds_r40_against_r60(cfg, repo, docs):
    """BRD 12.1 phase B: settings are for relay R-40, the original diagram shows R-60."""
    out = _tools(cfg, repo, docs).compare_document_field(
        "relay_model", "protection_settings", "resubmitted", "single_line_diagram", "original"
    )
    assert out["status"] == "calculated"
    assert (out["data"]["a"]["value"], out["data"]["b"]["value"]) == ("R-40", "R-60")
    assert out["data"]["values_match"] is False
    assert {"PS-01", "SLD-01"} <= set(out["record_ids"])


def test_document_versions_are_explicit(cfg, repo, docs):
    tools = _tools(cfg, repo, docs)
    assert tools.get_document("protection_settings", "original")["status"] == "not_found"
    assert tools.get_document("protection_settings", "resubmitted")["record_ids"] == ["PS-01"]


def test_every_cited_deficiency_needs_a_verdict(repo):
    """FR-032."""
    ctx = _ctx(repo)
    partial = CureVerification(
        letter_id="LTR-A-1042-01",
        new_issues=[],
        items=[
            CureItem(
                deficiency_id=DEFS[0], status=CureStatus.CURED, reasoning="5.0 MW", evidence=[]
            )
        ],
    )
    errors = [e for v in _validators(ctx) for e in v(partial, RetrievalRecorder("AG-03"))]
    assert any("FR-032" in e for e in errors)
