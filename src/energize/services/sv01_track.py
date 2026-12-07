"""SV-01 Track and checklist (FR-001 to FR-004, BR-001). Deterministic code, no model."""

from __future__ import annotations

from energize.config import TariffConfig, TrackConfig
from energize.domain.application import ApplicationForm
from energize.domain.common import SourceRef
from energize.domain.findings import Checklist, ChecklistItem, TrackAssignment
from energize.services.numeric import at_or_below


def _track_matches(
    track: TrackConfig, capacity_mw: float, technology: str, export_mode: str, tariff: TariffConfig
) -> bool:
    params = tariff.parameters
    if track.max_capacity_param is not None and not at_or_below(
        capacity_mw, params.get(track.max_capacity_param)
    ):
        return False  # BR-001: at the limit is eligible, above is not
    if track.min_capacity_exclusive_param is not None and at_or_below(
        capacity_mw, params.get(track.min_capacity_exclusive_param)
    ):
        return False
    return technology in track.technologies and export_mode in track.export_modes


def assign_track(
    *,
    capacity_mw: float,
    capacity_source: SourceRef,
    technology: str,
    export_mode: str,
    tariff: TariffConfig,
) -> TrackAssignment:
    """Assign exactly one track (FR-001). No match, or more than one, goes to the engineer (FR-004).

    Called at A2 with the form capacity, and again after SV-02 with the BR-002 screening capacity
    (OQ-07), so a verified capacity above a track limit is caught before screening.
    """
    matches = [
        t for t in tariff.tracks if _track_matches(t, capacity_mw, technology, export_mode, tariff)
    ]
    common = dict(
        capacity_mw=capacity_mw,
        capacity_source=capacity_source,
        technology=technology,
        export_mode=export_mode,
    )
    if len(matches) == 1:
        t = matches[0]
        return TrackAssignment(
            track_id=t.id,
            routed_to_engineer=False,
            reason=f"Matched track {t.id} ({t.name})",
            tariff_section=t.tariff_section,
            **common,
        )
    if not matches:
        reason = "No track rule matches capacity, technology and export; engineer to decide"
    else:
        ids = ", ".join(t.id for t in matches)
        reason = f"More than one track matches ({ids}); engineer to decide"
    return TrackAssignment(track_id=None, routed_to_engineer=True, reason=reason, **common)


def assign_track_from_form(form: ApplicationForm, tariff: TariffConfig) -> TrackAssignment:
    return assign_track(
        capacity_mw=form.generation_capacity_mw,
        capacity_source=SourceRef(
            kind="form", ref_id=form.application_id, locator="generation_capacity_mw"
        ),
        technology=form.technology.value,
        export_mode=form.export_mode.value,
        tariff=tariff,
    )


def build_checklist(form: ApplicationForm, track_id: str, tariff: TariffConfig) -> Checklist:
    """FR-002 / FR-003: required documents for the track, each marked present or missing."""
    track = next(t for t in tariff.tracks if t.id == track_id)
    by_type: dict[str, str] = {}
    for att in form.attachments:
        by_type.setdefault(att.document_type, att.doc_id)
    items = []
    for doc_type in track.required_documents:
        cfg = tariff.document_types[doc_type]
        if doc_type == "application_form":
            present, doc_id = True, form.application_id  # the form itself is the JSON record
        else:
            doc_id = by_type.get(doc_type)
            present = doc_id is not None
        items.append(
            ChecklistItem(
                document_type=doc_type,
                name=cfg.name,
                tariff_section=cfg.tariff_section,
                present=present,
                doc_id=doc_id,
            )
        )
    return Checklist(track_id=track_id, items=items)
