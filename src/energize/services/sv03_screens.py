"""SV-03 Technical screens (FR-016 to FR-020, FR-026, FR-035/036, BR-002, BR-005 to BR-007).

Deterministic arithmetic. Every result carries its formula, inputs and input sources (FR-019) so
a reviewer can recalculate it by hand. The study-path agent (AG-01) reuses `aggregate_generation`
through a calculation tool, so the agent never does arithmetic itself (build rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from energize.config import ScreenConfig, TariffConfig
from energize.domain.common import SourceKind, SourceRef, ValueOrigin
from energize.domain.findings import ScreeningRun, ScreenInput, ScreenOutcome, ScreenResult
from energize.domain.network import ExistingGenerator, LineSection, QueueProject
from energize.services.numeric import at_or_below, q


class ScreeningInputError(ValueError):
    pass


# --- BR-002 ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ScreeningCapacity:
    value_mw: float
    basis: str
    sources: list[SourceRef]
    verified: bool


def screening_capacity(
    *,
    form_mw: float,
    form_source: SourceRef,
    verified_mw: float | None,
    verified_source: SourceRef | None,
    mismatch_cured: bool,
) -> ScreeningCapacity:
    """BR-002: the larger of form and verified capacity until a mismatch is cured.

    After a cure the two agree within tolerance and the verified value is used (governing
    principle: screen on verified values). With no verified value the form value stands in and
    the input is flagged unverified (the value-not-found deficiency is already raised).
    """
    if verified_mw is None or verified_source is None:
        return ScreeningCapacity(
            form_mw, "Form value; no verified value available", [form_source], False
        )
    if mismatch_cured:
        return ScreeningCapacity(
            verified_mw, "Verified value (mismatch cured)", [verified_source], True
        )
    if verified_mw >= form_mw:
        basis = f"Larger of form ({q(form_mw)}) and verified ({q(verified_mw)}): verified (BR-002)"
        return ScreeningCapacity(verified_mw, basis, [verified_source, form_source], True)
    basis = f"Larger of form ({q(form_mw)}) and verified ({q(verified_mw)}): form (BR-002)"
    return ScreeningCapacity(form_mw, basis, [form_source, verified_source], True)


# --- BR-007 ----------------------------------------------------------------------------------


def queue_ahead(
    queue: Sequence[QueueProject], *, application_id: str, line_section_id: str
) -> list[QueueProject]:
    """Every project earlier in the queue on the same line section, any status."""
    own = [p for p in queue if p.application_id == application_id]
    if len(own) != 1:
        raise ScreeningInputError(
            f"application {application_id} must appear exactly once in the queue "
            f"(found {len(own)}) so queue-ahead projects can be determined"
        )
    position = own[0].queue_position
    return sorted(
        (p for p in queue if p.line_section_id == line_section_id and p.queue_position < position),
        key=lambda p: p.queue_position,
    )


@dataclass(frozen=True)
class AggregateBreakdown:
    total_mw: float
    inputs: list[ScreenInput]
    other_generation_mw: float  # existing + counted queue-ahead (everything except the project)


def aggregate_generation(
    *,
    project_mw: float,
    project_sources: list[SourceRef],
    project_verified: bool,
    existing: Sequence[ExistingGenerator],
    ahead: Sequence[QueueProject],
    counted_statuses: Sequence[str],
    exclude_queue_ids: Sequence[str] = (),
) -> AggregateBreakdown:
    """BR-007: project + existing generation + every queue-ahead project with a counted status.

    exclude_queue_ids exists only for AG-01 what-if calculations (e.g. "without Q-1003"); the
    screen itself never excludes a counted project.
    """
    inputs = [
        ScreenInput(
            name="project_capacity_mw",
            value=q(project_mw),
            unit="MW",
            origin=ValueOrigin.CALCULATED if project_verified else ValueOrigin.FORM,
            sources=project_sources,
            verified=project_verified,
        )
    ]
    other = 0.0
    for g in sorted(existing, key=lambda g: g.generator_id):
        other += g.capacity_mw
        inputs.append(
            ScreenInput(
                name=f"existing:{g.generator_id}",
                value=q(g.capacity_mw),
                unit="MW",
                origin=ValueOrigin.REFERENCE,
                sources=[
                    SourceRef(
                        kind=SourceKind.RECORD, ref_id=g.generator_id, locator="existing_generation"
                    )
                ],
            )
        )
    counted = {s.casefold() for s in counted_statuses}
    excluded = set(exclude_queue_ids)
    for p in ahead:
        if p.current_status.casefold() not in counted or p.queue_id in excluded:
            continue
        other += p.capacity_mw
        inputs.append(
            ScreenInput(
                name=f"queue_ahead:{p.queue_id}",
                value=q(p.capacity_mw),
                unit="MW",
                origin=ValueOrigin.REFERENCE,
                sources=[
                    SourceRef(
                        kind=SourceKind.RECORD,
                        ref_id=p.queue_id,
                        locator=f"queue status={p.current_status}",
                    )
                ],
            )
        )
    return AggregateBreakdown(q(project_mw + other), inputs, q(other))


# --- screens ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ScreeningContext:
    capacity: ScreeningCapacity
    line_section: LineSection
    existing: Sequence[ExistingGenerator]
    ahead: Sequence[QueueProject]
    # Source of the project's fault contribution is open (OQ-05); None makes the short-circuit
    # screen NOT_EVALUATED rather than guessing.
    project_fault_contribution: ScreenInput | None = None


def _ls_input(name: str, value: float | None, unit: str, ls: LineSection) -> ScreenInput | None:
    if value is None:
        return None
    return ScreenInput(
        name=name,
        value=q(value),
        unit=unit,
        origin=ValueOrigin.REFERENCE,
        sources=[SourceRef(kind=SourceKind.RECORD, ref_id=ls.line_section_id, locator=name)],
    )


def _not_evaluated(key: str, cfg: ScreenConfig, note: str) -> ScreenResult:
    return ScreenResult(
        screen_id=key,
        name=cfg.name,
        rule=cfg.rule,
        tariff_section=cfg.tariff_section,
        formula=f"{cfg.lhs} <= {cfg.factor_param} x {cfg.rhs}",
        inputs=[],
        lhs_value=None,
        limit_value=None,
        outcome=ScreenOutcome.NOT_EVALUATED,
        note=note,
    )


def run_screen(
    key: str, cfg: ScreenConfig, ctx: ScreeningContext, tariff: TariffConfig
) -> ScreenResult:
    if not cfg.enabled or cfg.factor_param is None:
        return _not_evaluated(key, cfg, f"Screen not configured (rule {cfg.rule}); see OQ-03")

    factor = tariff.parameters.get(cfg.factor_param)
    agg: AggregateBreakdown | None = None

    if cfg.lhs == "aggregate_generation_mw":
        agg = aggregate_generation(
            project_mw=ctx.capacity.value_mw,
            project_sources=ctx.capacity.sources,
            project_verified=ctx.capacity.verified,
            existing=ctx.existing,
            ahead=ctx.ahead,
            counted_statuses=tariff.queue.counted_statuses,
        )
        lhs_value, lhs_inputs = agg.total_mw, agg.inputs
    elif cfg.lhs == "project_fault_contribution_ka":
        if ctx.project_fault_contribution is None:
            return _not_evaluated(key, cfg, "Project fault contribution not available (OQ-05)")
        lhs_value, lhs_inputs = (
            ctx.project_fault_contribution.value,
            [ctx.project_fault_contribution],
        )
    else:
        return _not_evaluated(key, cfg, f"Unknown quantity {cfg.lhs!r}")

    rhs_map = {
        "line_section_peak_load_mw": (ctx.line_section.peak_load_mw, "MW"),
        "available_fault_current_ka": (ctx.line_section.available_fault_current_ka, "kA"),
        "transformer_rating_mva": (ctx.line_section.transformer_rating_mva, "MVA"),
    }
    if cfg.rhs not in rhs_map:
        return _not_evaluated(key, cfg, f"Unknown quantity {cfg.rhs!r}")
    rhs_input = _ls_input(cfg.rhs, *rhs_map[cfg.rhs], ctx.line_section)
    if rhs_input is None:
        return _not_evaluated(key, cfg, f"{cfg.rhs} missing for {ctx.line_section.line_section_id}")

    factor_input = ScreenInput(
        name=cfg.factor_param,
        value=factor,
        unit="ratio",
        origin=ValueOrigin.CONFIG,
        sources=[SourceRef(kind=SourceKind.CONFIG, ref_id="tariff.yaml", locator=cfg.factor_param)],
    )
    limit = q(factor * rhs_input.value)
    passed = at_or_below(lhs_value, limit)  # BR-005/BR-006: exactly at the limit passes

    export_limit, export_note = None, None
    if cfg.kind == "aggregate" and not passed and agg is not None:
        export_limit, export_note = _export_limit_to_pass(limit, agg, ctx.capacity.value_mw)

    return ScreenResult(
        screen_id=key,
        name=cfg.name,
        rule=cfg.rule,
        tariff_section=cfg.tariff_section,
        formula=(
            f"{cfg.lhs} <= {cfg.factor_param} x {cfg.rhs}: "
            f"{q(lhs_value)} <= {factor} x {rhs_input.value} = {limit}"
        ),
        inputs=[*lhs_inputs, factor_input, rhs_input],
        lhs_value=q(lhs_value),
        limit_value=limit,
        outcome=ScreenOutcome.PASS if passed else ScreenOutcome.FAIL,
        export_limit_to_pass_mw=export_limit,
        export_limit_note=export_note,
    )


def _export_limit_to_pass(
    limit: float, agg: AggregateBreakdown, project_mw: float
) -> tuple[float | None, str]:
    """FR-026: the export limit X with other_generation + X <= limit.

    If other generation alone already exceeds the limit there is no positive X; the result is None
    with the reason, never a negative number.
    """
    x = q(limit - agg.other_generation_mw)
    if x <= 0:
        return None, (
            f"No export limit passes: other generation ({agg.other_generation_mw} MW) already "
            f"reaches or exceeds the limit ({limit} MW); limit minus other generation = {x} MW"
        )
    return (
        x,
        f"Export limit {x} MW = limit {limit} MW - other generation {agg.other_generation_mw} MW",
    )


def run_screens(*, track_id: str, ctx: ScreeningContext, tariff: TariffConfig) -> ScreeningRun:
    """FR-018: run every screen configured for the track."""
    track = next(t for t in tariff.tracks if t.id == track_id)
    return ScreeningRun(
        screening_capacity_mw=q(ctx.capacity.value_mw),
        screening_capacity_basis=ctx.capacity.basis,
        results=[run_screen(k, tariff.screens[k], ctx, tariff) for k in track.screens],
    )


def mark_changes(previous: ScreeningRun, current: ScreeningRun) -> ScreeningRun:
    """FR-036: mark each result that changed between phases (outcome, value or limit)."""
    prev = {r.screen_id: r for r in previous.results}
    marked = []
    for r in current.results:
        p = prev.get(r.screen_id)
        changed = p is None or (p.outcome, p.lhs_value, p.limit_value) != (
            r.outcome,
            r.lhs_value,
            r.limit_value,
        )
        marked.append(r.model_copy(update={"changed_since_previous_phase": changed}))
    return current.model_copy(update={"results": marked})
