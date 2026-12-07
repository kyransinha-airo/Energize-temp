"""SV-04 Review clocks (FR-037 to FR-041, BR-010 to BR-014). Deterministic code, no model.

The clock is computed from the event list each time (event-sourced), so the same events and
as-of date always give the same state (NFR-001), and either phase can be replayed from its
pre-loaded events (NFR-008).

Conventions that the BRD leaves open are isolated here and flagged:
  * whether the receipt date is business day 1 (tariff.yaml clock.count_receipt_day, OQ-06)
  * the restart date counts as a running day (OQ-06)
  * while paused, the alert tier follows the nearest open cure window (OQ-10)
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from energize.config import OperatorConfig, TariffConfig
from energize.domain.clock import (
    AlertTier,
    ClockEvent,
    ClockEventType,
    ClockState,
    ClockStatus,
    CureWindowState,
)
from energize.services.calendar import BusinessCalendar

_PAUSE = {ClockEventType.LETTER_ISSUED}
_RESUME = {ClockEventType.ALL_CURED}
_STOP = {ClockEventType.DEEMED_COMPLETE}


def alert_tier(days_remaining: int, operator: OperatorConfig) -> AlertTier:
    """BR-014: amber at the amber threshold, red at the red threshold; ties take the higher tier."""
    if days_remaining <= operator.RED_DAYS:
        return AlertTier.RED
    if days_remaining <= operator.AMBER_DAYS:
        return AlertTier.AMBER
    return AlertTier.GREEN


def _status_on(day: date, ordered: Sequence[ClockEvent]) -> ClockStatus:
    status = ClockStatus.RUNNING
    for ev in ordered:
        if ev.on > day:
            break
        if ev.type in _STOP:
            status = ClockStatus.COMPLETE
        elif ev.type in _PAUSE and status == ClockStatus.RUNNING:
            status = ClockStatus.PAUSED  # BR-010: the issue date is the first paused day
        elif ev.type in _RESUME and status == ClockStatus.PAUSED:
            status = ClockStatus.RUNNING  # FR-039; restart day counts as running (OQ-06)
    return status


def compute_clock(
    *,
    received: date,
    events: Sequence[ClockEvent],
    as_of: date,
    calendar: BusinessCalendar,
    tariff: TariffConfig,
    operator: OperatorConfig,
) -> ClockState:
    period = tariff.parameters.REVIEW_PERIOD_BD
    cure_bd = tariff.parameters.CURE_WINDOW_BD
    ordered = sorted(
        (e for e in events if e.type != ClockEventType.RECEIVED), key=lambda e: e.on
    )  # stable sort keeps same-day order as recorded

    # FR-037: the clock starts at receipt.
    first_day = (
        calendar.first_business_day_on_or_after(received)
        if tariff.clock.count_receipt_day
        else calendar.next_business_day(received)
    )

    elapsed = 0
    if as_of >= first_day:
        for d in calendar.iter_business_days(first_day, as_of):
            if _status_on(d, ordered) == ClockStatus.RUNNING:
                elapsed += 1
    status = _status_on(as_of, ordered)
    remaining = period - elapsed

    paused_since = None
    if status == ClockStatus.PAUSED:
        paused_since = max(e.on for e in ordered if e.on <= as_of and e.type in _PAUSE)

    # Day number in the BRD's sense: running -> today's day; paused -> the first paused day.
    if status == ClockStatus.RUNNING:
        day_number = (
            elapsed if as_of >= first_day and calendar.is_business_day(as_of) else elapsed + 1
        )
        due = calendar.add_business_days(as_of, max(remaining, 0)) if remaining > 0 else as_of
    elif status == ClockStatus.PAUSED:
        day_number, due = elapsed + 1, None
    else:
        day_number, due = None, None

    # Cure windows: one per deficiency, opened by the letter that raised it (BR-011, BR-013).
    windows: dict[str, CureWindowState] = {}
    cured: set[str] = set()
    for ev in ordered:
        if ev.on > as_of:
            break
        if ev.type == ClockEventType.LETTER_ISSUED:
            due_date = calendar.add_business_days(ev.on, cure_bd)
            for def_id in ev.opens_cure_window_for:
                windows[def_id] = CureWindowState(
                    deficiency_id=def_id,
                    window_start=ev.on,
                    due_date=due_date,
                    business_days_remaining=0,
                    expired=False,
                )
        cured.update(ev.cures)
        if ev.type == ClockEventType.ALL_CURED:
            cured.update(windows)

    open_windows = []
    for def_id, w in windows.items():
        if def_id in cured:
            continue
        left = calendar.business_days_between(as_of, w.due_date) if as_of <= w.due_date else -1
        open_windows.append(
            w.model_copy(
                update={"business_days_remaining": max(left, 0), "expired": as_of > w.due_date}
            )
        )
    open_windows.sort(key=lambda w: (w.due_date, w.deficiency_id))

    # FR-040 / BR-014 alert tier
    if status == ClockStatus.RUNNING:
        tier, basis = alert_tier(remaining, operator), "review clock"
    elif status == ClockStatus.PAUSED and open_windows:
        nearest = min(w.business_days_remaining for w in open_windows)
        tier, basis = alert_tier(nearest, operator), "nearest open cure window (OQ-10)"
    else:
        tier, basis = AlertTier.GREEN, "no running clock"

    return ClockState(
        as_of=as_of,
        status=status,
        review_period_bd=period,
        review_days_elapsed=elapsed,
        review_days_remaining=remaining,
        review_day_number=day_number,
        review_due_date=due if status == ClockStatus.RUNNING else None,
        paused_since=paused_since,
        cure_windows=open_windows,
        alert_tier=tier,
        alert_basis=basis,
        deemed_withdrawal_review=any(w.expired for w in open_windows),  # FR-041
    )
