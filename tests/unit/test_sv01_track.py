from energize.domain.common import SourceKind, SourceRef
from energize.services.sv01_track import assign_track, assign_track_from_form, build_checklist

SRC = SourceRef(kind=SourceKind.FORM, ref_id="A-1042")


def _assign(cfg, mw, tech="solar_plus_storage", export="full"):
    return assign_track(
        capacity_mw=mw, capacity_source=SRC, technology=tech, export_mode=export, tariff=cfg.tariff
    )


def test_golden_application_is_fast_track(cfg, repo):
    t = assign_track_from_form(repo.get_application("A-1042"), cfg.tariff)
    assert t.track_id == "FAST" and not t.routed_to_engineer


def test_capacity_exactly_at_limit_is_eligible(cfg):
    """BR-001 / VS-02."""
    assert _assign(cfg, 5.0).track_id == "FAST"


def test_above_limit_matches_no_track_and_goes_to_engineer(cfg):
    """FR-004."""
    t = _assign(cfg, 5.01)
    assert t.track_id is None and t.routed_to_engineer


def test_checklist_marks_missing_protection_settings(cfg, repo):
    """FR-002 / FR-003; golden scenario: protection settings missing."""
    checklist = build_checklist(repo.get_application("A-1042"), "FAST", cfg.tariff)
    assert [i.document_type for i in checklist.missing] == ["protection_settings"]
    assert all(i.tariff_section for i in checklist.items)
