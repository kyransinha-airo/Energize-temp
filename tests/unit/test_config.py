from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from energize.config import TariffConfig, load_config
from energize.domain.common import SourceKind, SourceRef
from energize.services.sv01_track import assign_track

ROOT = Path(__file__).resolve().parents[2]


def test_brd_values_are_configured(cfg):
    p = cfg.tariff.parameters
    assert p.FAST_TRACK_LIMIT_MW == 5.0  # BRD 12.1
    assert p.PENETRATION_FACTOR == 0.15
    assert p.REVIEW_PERIOD_BD == 10
    assert p.CURE_WINDOW_BD == 15


def test_change_one_limit_changes_behaviour(cfg):
    """NFR-010: change one limit in configuration and re-run."""
    src = SourceRef(kind=SourceKind.FORM, ref_id="A-1042")
    before = assign_track(
        capacity_mw=4.8,
        capacity_source=src,
        technology="solar_plus_storage",
        export_mode="full",
        tariff=cfg.tariff,
    )
    raw = yaml.safe_load((ROOT / "config" / "tariff.yaml").read_text())
    raw["parameters"]["FAST_TRACK_LIMIT_MW"] = 4.0
    after = assign_track(
        capacity_mw=4.8,
        capacity_source=src,
        technology="solar_plus_storage",
        export_mode="full",
        tariff=TariffConfig.model_validate(raw),
    )
    assert before.track_id == "FAST"
    assert after.track_id is None and after.routed_to_engineer


def test_unknown_reference_in_config_fails_loudly():
    raw = yaml.safe_load((ROOT / "config" / "tariff.yaml").read_text())
    raw["tracks"][0]["required_documents"].append("not_a_document")
    with pytest.raises(ValidationError):
        TariffConfig.model_validate(raw)


def test_repo_config_loads():
    load_config(ROOT / "config")
