"""SV-02 Consistency check (FR-008 to FR-011, BR-003, BR-004). Deterministic code, no model.

Produces every deficiency with its tariff citation and the document it was found in:
missing documents, values not found, mismatches, and route parcels outside site control.
"""

from __future__ import annotations

from typing import Any

from energize.config import ConsistencyRule, OperatorConfig, TariffConfig
from energize.domain.application import ApplicationForm
from energize.domain.common import SourceKind, SourceRef, ValueOrigin
from energize.domain.findings import (
    Checklist,
    ConsistencyResult,
    Deficiency,
    DeficiencyKind,
    DocumentExtraction,
    ExtractedValue,
)
from energize.services.numeric import within_tolerance

SITE_CONTROL_DOC = "site_control"
EQUIPMENT_DOC = "equipment_spec"
VERIFIED_CAPACITY_FIELD = "total_nameplate_mw"


def _norm_text(v: Any) -> str:
    return " ".join(str(v).split()).casefold()


def _norm_parcel(p: str) -> str:
    return p.strip().upper()


def _with_unit(value: Any, ref: ExtractedValue) -> str:
    return f"{value} {ref.unit}" if ref.unit and isinstance(value, (int, float)) else str(value)


def _doc_source(v: ExtractedValue) -> SourceRef:
    return SourceRef(
        kind=SourceKind.DOCUMENT if v.origin != ValueOrigin.CALCULATED else SourceKind.CALCULATION,
        ref_id=v.doc_id,
        page=v.page,
        locator=v.field,
        quote=v.quote,
    )


def _values_agree(a: Any, b: Any, rule: ConsistencyRule, operator: OperatorConfig) -> bool:
    if rule.comparison == "exact":
        return _norm_text(a) == _norm_text(b)
    tol = operator.VALUE_TOLERANCE
    a_f, b_f = float(a), float(b)
    amount = tol.amount if tol.mode == "absolute" else tol.amount * abs(b_f)
    return within_tolerance(a_f, b_f, amount)  # BR-003: exactly at tolerance agrees


def check_consistency(
    *,
    form: ApplicationForm,
    checklist: Checklist,
    extractions: dict[str, DocumentExtraction],
    tariff: TariffConfig,
    operator: OperatorConfig,
) -> ConsistencyResult:
    """Run SV-02. `extractions` is keyed by document type (one document per type in the PoC)."""
    deficiencies: list[Deficiency] = []
    form_ref = SourceRef(kind=SourceKind.FORM, ref_id=form.application_id, locator="attachments")

    # FR-009: every missing document
    missing_types = {item.document_type for item in checklist.missing}
    for item in checklist.missing:
        deficiencies.append(
            Deficiency(
                deficiency_id=f"DEF-MISSING-{item.document_type}",
                kind=DeficiencyKind.MISSING_DOCUMENT,
                description=f"Required document not provided: {item.name}",
                tariff_section=item.tariff_section,
                sources=[form_ref],
            )
        )

    # FR-009: every stated value the document does not contain (derived values are skipped:
    # the inputs they depend on are already reported).
    for doc_type, extraction in sorted(extractions.items()):
        section = tariff.document_types[doc_type].tariff_section
        for v in extraction.values:
            if v.found or v.origin == ValueOrigin.CALCULATED:
                continue
            deficiencies.append(
                Deficiency(
                    deficiency_id=f"DEF-NOTFOUND-{doc_type}-{v.field}",
                    kind=DeficiencyKind.VALUE_NOT_FOUND,
                    description=f"{tariff.document_types[doc_type].name} does not state {v.field}",
                    tariff_section=section,
                    sources=[SourceRef(kind=SourceKind.DOCUMENT, ref_id=v.doc_id, locator=v.field)],
                )
            )

    # FR-008: configured comparisons, with tolerance from configuration
    for rule in tariff.consistency_rules:
        d = _apply_rule(rule, form, extractions, missing_types, operator)
        if d is not None:
            deficiencies.append(d)

    # FR-011 / BR-004: route parcels not covered by site control
    uncovered, site_defs = _site_control_gaps(form, extractions, tariff, missing_types)
    deficiencies.extend(site_defs)

    verified = extractions.get(EQUIPMENT_DOC)
    cap = verified.get(VERIFIED_CAPACITY_FIELD) if verified else None
    cap_ok = cap is not None and cap.found and isinstance(cap.value, (int, float))
    return ConsistencyResult(
        deficiencies=deficiencies,
        uncovered_route_parcels=uncovered,
        verified_capacity_mw=float(cap.value) if cap_ok else None,  # type: ignore[union-attr,arg-type]
        verified_capacity_source=_doc_source(cap) if cap_ok else None,  # type: ignore[arg-type]
    )


def _apply_rule(
    rule: ConsistencyRule,
    form: ApplicationForm,
    extractions: dict[str, DocumentExtraction],
    missing_types: set[str],
    operator: OperatorConfig,
) -> Deficiency | None:
    if rule.kind == "form_vs_document":
        assert rule.document_type and rule.document_field and rule.form_field
        if rule.document_type in missing_types or rule.document_type not in extractions:
            return None  # the missing document is already a deficiency
        doc_val = extractions[rule.document_type].get(rule.document_field)
        if doc_val is None or not doc_val.found:
            return None  # reported as value not found
        form_val = form.form_value(rule.form_field)
        if _values_agree(form_val, doc_val.value, rule, operator):
            return None
        return Deficiency(
            deficiency_id=f"DEF-MISMATCH-{rule.id}",
            kind=DeficiencyKind.VALUE_MISMATCH,
            description=(
                f"{rule.description} do not agree: form states {_with_unit(form_val, doc_val)}, "
                f"{rule.document_type} states {_with_unit(doc_val.value, doc_val)}"
            ),
            tariff_section=rule.tariff_section,
            sources=[
                SourceRef(
                    kind=SourceKind.FORM, ref_id=form.application_id, locator=rule.form_field
                ),
                _doc_source(doc_val),
            ],
            rule_id=rule.id,
            form_value=form_val,
            document_value=doc_val.value,
        )

    assert rule.left and rule.right
    vals = []
    for ref in (rule.left, rule.right):
        if ref.document_type in missing_types or ref.document_type not in extractions:
            return None
        v = extractions[ref.document_type].get(ref.field)
        if v is None or not v.found:
            return None
        vals.append(v)
    left, right = vals
    if _values_agree(left.value, right.value, rule, operator):
        return None
    return Deficiency(
        deficiency_id=f"DEF-MISMATCH-{rule.id}",
        kind=DeficiencyKind.VALUE_MISMATCH,
        description=(
            f"{rule.description} do not agree: {rule.left.document_type} states "
            f"{_with_unit(left.value, left)}, {rule.right.document_type} states "
            f"{_with_unit(right.value, right)}"
        ),
        tariff_section=rule.tariff_section,
        sources=[_doc_source(left), _doc_source(right)],
        rule_id=rule.id,
        document_value=left.value,
    )


def _site_control_gaps(
    form: ApplicationForm,
    extractions: dict[str, DocumentExtraction],
    tariff: TariffConfig,
    missing_types: set[str],
) -> tuple[list[str], list[Deficiency]]:
    route = [_norm_parcel(p) for p in form.route_parcels]
    if SITE_CONTROL_DOC in missing_types or SITE_CONTROL_DOC not in extractions:
        # Without site-control evidence no parcel is covered. The missing document is already a
        # deficiency, so no per-parcel deficiencies are added, but AG-02 still gets the list.
        return route, []
    covered_val = extractions[SITE_CONTROL_DOC].get("parcels_covered")
    covered_list = covered_val.value if covered_val and covered_val.found else []
    covered = {_norm_parcel(p) for p in (covered_list or [])}  # type: ignore[union-attr]
    uncovered = [p for p in route if p not in covered]
    defs = [
        Deficiency(
            deficiency_id=f"DEF-SITECTL-{p}",
            kind=DeficiencyKind.SITE_CONTROL_GAP,
            description=f"Proposed route crosses parcel {p}, which site control does not cover",
            tariff_section=tariff.site_control.tariff_section,
            sources=[
                SourceRef(
                    kind=SourceKind.FORM, ref_id=form.application_id, locator="route_parcels"
                ),
                _doc_source(covered_val)
                if covered_val
                else SourceRef(kind=SourceKind.DOCUMENT, ref_id="site_control"),
            ],
            parcel_id=p,
        )
        for p in uncovered
    ]
    return uncovered, defs
