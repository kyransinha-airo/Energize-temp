from energize.domain.common import ValueOrigin
from energize.domain.findings import DeficiencyKind, DocumentExtraction, ExtractedValue
from energize.services.sv01_track import build_checklist
from energize.services.sv02_consistency import check_consistency
from tests.helpers import golden_extractions


def _run(cfg, repo, extractions=None, form=None):
    form = form or repo.get_application("A-1042")
    return check_consistency(
        form=form,
        checklist=build_checklist(form, "FAST", cfg.tariff),
        extractions=extractions if extractions is not None else golden_extractions(cfg),
        tariff=cfg.tariff,
        operator=cfg.operator,
    )


def test_golden_phase_a_raises_exactly_three_cited_deficiencies(cfg, repo):
    """BRD 12.1 / acceptance 'Application review': three deficiencies, each with citation."""
    result = _run(cfg, repo)
    ids = sorted(d.deficiency_id for d in result.deficiencies)
    assert ids == [
        "DEF-MISMATCH-CR-CAPACITY",
        "DEF-MISSING-protection_settings",
        "DEF-SITECTL-P-18",
    ]
    for d in result.deficiencies:
        assert d.tariff_section and d.sources  # FR-010, OBJ-02
    mismatch = next(d for d in result.deficiencies if d.kind == DeficiencyKind.VALUE_MISMATCH)
    assert (mismatch.form_value, mismatch.document_value) == (4.8, 5.0)
    assert result.uncovered_route_parcels == ["P-18"]  # FR-011
    assert result.verified_capacity_mw == 5.0  # 5 x 1.0 MW, calculated in code


def test_difference_exactly_at_tolerance_agrees(cfg, repo):
    """BR-003 boundary."""
    tol = cfg.operator.VALUE_TOLERANCE.amount
    form = repo.get_application("A-1042").model_copy(update={"generation_capacity_mw": 5.0 - tol})
    ids = {d.deficiency_id for d in _run(cfg, repo, form=form).deficiencies}
    assert "DEF-MISMATCH-CR-CAPACITY" not in ids
    form = form.model_copy(update={"generation_capacity_mw": 5.0 - tol - 0.001})
    ids = {d.deficiency_id for d in _run(cfg, repo, form=form).deficiencies}
    assert "DEF-MISMATCH-CR-CAPACITY" in ids


def test_value_not_found_is_a_deficiency_not_an_inference(cfg, repo):
    """FR-007 / FR-009."""
    ex = golden_extractions(cfg)
    sld = ex["single_line_diagram"]
    values = [
        v
        if v.field != "relay_model"
        else v.model_copy(update={"found": False, "value": None, "page": None, "quote": None})
        for v in sld.values
    ]
    ex["single_line_diagram"] = sld.model_copy(update={"values": values})
    kinds = {d.deficiency_id: d.kind for d in _run(cfg, repo, extractions=ex).deficiencies}
    assert kinds["DEF-NOTFOUND-single_line_diagram-relay_model"] == DeficiencyKind.VALUE_NOT_FOUND


def test_document_to_document_mismatch(cfg, repo):
    """Relay model in protection settings vs single-line diagram (the phase B R-40/R-60 case)."""
    ex = golden_extractions(cfg)
    ex["protection_settings"] = DocumentExtraction(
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
                origin=ValueOrigin.EXTRACTED,
            )
        ],
    )
    form = repo.get_resubmission("A-1042").revised_form
    ids = {d.deficiency_id for d in _run(cfg, repo, extractions=ex, form=form).deficiencies}
    assert "DEF-MISMATCH-CR-RELAY" in ids
    assert "DEF-MISSING-protection_settings" not in ids
