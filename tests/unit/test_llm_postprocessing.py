"""Deterministic checks around the two model calls (no model is called here)."""

from energize.llm.lm01_extraction import ExtractionResponse, StatedValue, to_extraction
from energize.llm.lm02_letters import LetterDrafter, LetterFacts, render, validate_template
from energize.llm.pinning import PinnedOutputStore
from energize.settings import LlmMode

PAGES = ["Equipment specification.", "Inverters: 5 units, model INV-1000, rated 1000 kW AC each."]


def _sv(field, value, unit=None, page=2, quote=None, found=True):
    return StatedValue(
        field=field, found=found, value_text=value, unit_text=unit, page=page, quote=quote
    )


def test_extraction_verifies_quotes_converts_units_and_derives_total(cfg):
    response = ExtractionResponse(
        values=[
            _sv("inverter_model", "INV-1000", quote="model INV-1000"),
            _sv("inverter_count", "5", quote="Inverters: 5 units"),
            _sv("inverter_unit_rating_mw", "1000", unit="kW", quote="rated 1000 kW AC each"),
        ]
    )
    ex, warnings = to_extraction(
        doc_id="EQ-01",
        document_type="equipment_spec",
        response=response,
        pages=PAGES,
        cfg=cfg.extraction.document_types["equipment_spec"],
    )
    assert ex.get("inverter_unit_rating_mw").value == 1.0  # kW -> MW in code
    total = ex.get("total_nameplate_mw")
    assert total.value == 5.0 and total.origin == "calculated" and total.formula
    assert not warnings


def test_unverifiable_quote_becomes_not_found(cfg):
    """FR-007: a value that cannot be traced to its page is not accepted."""
    response = ExtractionResponse(
        values=[
            _sv("inverter_model", "INV-1000", quote="model INV-1000"),
            _sv("inverter_count", "6", quote="Inverters: 6 units"),  # not on the page
        ]
    )
    ex, warnings = to_extraction(
        doc_id="EQ-01",
        document_type="equipment_spec",
        response=response,
        pages=PAGES,
        cfg=cfg.extraction.document_types["equipment_spec"],
    )
    assert ex.get("inverter_count").found is False
    assert ex.get("inverter_unit_rating_mw").found is False  # not reported at all
    assert ex.get("total_nameplate_mw").found is False
    assert any("quote not on page" in w for w in warnings)


FACTS = LetterFacts(
    letter_type="deficiency",
    tokens={"APPLICATION_ID": "A-1042", "DEF_1_DESCRIPTION": "Missing protection settings"},
    issue_time_tokens=["LETTER_DATE"],
    outline=["{{APPLICATION_ID}} {{LETTER_DATE}}", "1. {{DEF_1_DESCRIPTION}}"],
    based_on_finding_ids=["completeness-A-001"],
)


def test_letter_template_must_keep_every_value_and_invent_none():
    """FR-028: figures are locked; the model only writes prose around placeholders."""
    assert (
        validate_template(
            "Dear applicant, {{APPLICATION_ID}} {{LETTER_DATE}} {{DEF_1_DESCRIPTION}}", FACTS
        )
        == []
    )
    errors = validate_template("Dear applicant, {{APPLICATION_ID}} {{CAPACITY}}", FACTS)
    assert any("omits" in e for e in errors) and any("unknown" in e for e in errors)
    assert (
        render("{{APPLICATION_ID}} on {{LETTER_DATE}}", FACTS.tokens) == "A-1042 on {{LETTER_DATE}}"
    )


def test_drafter_falls_back_to_template_when_disabled(tmp_path):
    """NFR-006 / NFR-007: the engineer can always finish the letter."""
    d = LetterDrafter(
        model=None, mode=LlmMode.LIVE, pinned=PinnedOutputStore(tmp_path), enabled=False
    )
    out = d.draft(FACTS)
    assert out.generated_by == "template-fallback"
    assert out.template_body == "\n".join(FACTS.outline)
