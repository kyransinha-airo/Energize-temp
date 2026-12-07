"""Typed loading of the YAML configuration in config/ (NFR-010).

Code reads limits, periods, tracks, documents and screens only through these models, so a change
to a YAML value changes behaviour without a code change ("change one limit and re-run").
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- tariff.yaml -----------------------------------------------------------------------------


class TariffParameters(_Strict):
    FAST_TRACK_LIMIT_MW: float
    PENETRATION_FACTOR: float
    SHORT_CIRCUIT_FACTOR: float
    REVIEW_PERIOD_BD: int
    CURE_WINDOW_BD: int

    def get(self, name: str) -> float:
        return float(getattr(self, name))


class ClockConfig(_Strict):
    count_receipt_day: bool = False


class DocumentTypeConfig(_Strict):
    name: str
    tariff_section: str


class TrackConfig(_Strict):
    id: str
    name: str
    tariff_section: str
    max_capacity_param: str | None = None
    min_capacity_exclusive_param: str | None = None
    technologies: list[str]
    export_modes: list[str]
    required_documents: list[str]
    screens: list[str]


class FieldRef(_Strict):
    document_type: str
    field: str


class ConsistencyRule(_Strict):
    id: str
    description: str
    kind: Literal["form_vs_document", "document_vs_document"]
    comparison: Literal["numeric_tolerance", "exact"]
    tariff_section: str
    # form_vs_document
    form_field: str | None = None
    document_type: str | None = None
    document_field: str | None = None
    # document_vs_document
    left: FieldRef | None = None
    right: FieldRef | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> ConsistencyRule:
        if self.kind == "form_vs_document":
            if not (self.form_field and self.document_type and self.document_field):
                raise ValueError(
                    f"{self.id}: form_vs_document needs form_field/document_type/field"
                )
        elif not (self.left and self.right):
            raise ValueError(f"{self.id}: document_vs_document needs left and right")
        return self


class SiteControlConfig(_Strict):
    tariff_section: str


class ScreenConfig(_Strict):
    name: str
    rule: str
    kind: Literal["aggregate", "project"]
    lhs: str
    factor_param: str | None
    rhs: str
    tariff_section: str
    enabled: bool = True


class QueueConfig(_Strict):
    counted_statuses: list[str]


class LettersConfig(_Strict):
    approval_letter_types: list[str]


class TariffConfig(_Strict):
    tariff_id: str
    version: str
    parameters: TariffParameters
    clock: ClockConfig = ClockConfig()
    document_types: dict[str, DocumentTypeConfig]
    tracks: list[TrackConfig]
    consistency_rules: list[ConsistencyRule]
    site_control: SiteControlConfig
    screens: dict[str, ScreenConfig]
    queue: QueueConfig
    letters: LettersConfig

    @model_validator(mode="after")
    def _check_references(self) -> TariffConfig:
        params = set(TariffParameters.model_fields)
        for track in self.tracks:
            for doc in track.required_documents:
                if doc not in self.document_types:
                    raise ValueError(f"track {track.id}: unknown document type {doc!r}")
            for screen in track.screens:
                if screen not in self.screens:
                    raise ValueError(f"track {track.id}: unknown screen {screen!r}")
            for p in (track.max_capacity_param, track.min_capacity_exclusive_param):
                if p is not None and p not in params:
                    raise ValueError(f"track {track.id}: unknown parameter {p!r}")
        for key, screen in self.screens.items():
            if screen.enabled and screen.factor_param not in params:
                raise ValueError(f"screen {key}: enabled screen needs a known factor_param")
        return self


# --- operator.yaml ---------------------------------------------------------------------------


class ToleranceConfig(_Strict):
    mode: Literal["absolute", "relative"]
    amount: float = Field(ge=0)


class OperatorConfig(_Strict):
    VALUE_TOLERANCE: ToleranceConfig
    AMBER_DAYS: int
    RED_DAYS: int
    LETTER_CONTACT: str

    @model_validator(mode="after")
    def _check_tiers(self) -> OperatorConfig:
        if self.RED_DAYS > self.AMBER_DAYS:
            raise ValueError("RED_DAYS must not exceed AMBER_DAYS")
        return self


# --- extraction.yaml -------------------------------------------------------------------------


FieldType = Literal["string", "integer", "number", "string_list", "date"]


class ExtractionField(_Strict):
    name: str
    type: FieldType
    unit: str | None = None
    description: str


class DerivedField(_Strict):
    name: str
    unit: str | None = None
    product_of: list[str]


class DocumentExtractionConfig(_Strict):
    fields: list[ExtractionField]
    derived: list[DerivedField] = []


class ExtractionConfig(_Strict):
    document_types: dict[str, DocumentExtractionConfig]


# --- bundle ----------------------------------------------------------------------------------


class AppConfig(_Strict):
    tariff: TariffConfig
    operator: OperatorConfig
    extraction: ExtractionConfig


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(config_dir: Path) -> AppConfig:
    return AppConfig(
        tariff=TariffConfig.model_validate(_read_yaml(config_dir / "tariff.yaml")),
        operator=OperatorConfig.model_validate(_read_yaml(config_dir / "operator.yaml")),
        extraction=ExtractionConfig.model_validate(_read_yaml(config_dir / "extraction.yaml")),
    )
