"""Review clock events and state (SV-04, FR-037 to FR-041, BR-010 to BR-014)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from energize.domain.common import Model


class ClockEventType(StrEnum):
    RECEIVED = "received"  # FR-037
    LETTER_ISSUED = "letter_issued"  # FR-038 (deficiency or follow-up letter)
    RESUBMISSION_RECEIVED = "resubmission_received"
    CURES_RECORDED = "cures_recorded"  # engineer-approved cures, dated at the resubmission
    ALL_CURED = "all_cured"  # FR-039: restart
    DEEMED_COMPLETE = "deemed_complete"


class ClockEvent(Model):
    type: ClockEventType
    on: date
    letter_id: str | None = None
    # Deficiencies that open a cure window with this event. On the first deficiency letter this is
    # every item; on a follow-up letter only NEW items get a fresh window (BR-013).
    opens_cure_window_for: list[str] = []
    # Deficiencies resolved by this event (used to close cure windows).
    cures: list[str] = []
    note: str | None = None


class ClockStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETE = "complete"


class AlertTier(StrEnum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"


class CureWindowState(Model):
    deficiency_id: str
    window_start: date  # letter issue date
    due_date: date  # last business day on which a response is in time (BR-011)
    business_days_remaining: int
    expired: bool


class ClockState(Model):
    as_of: date
    status: ClockStatus
    review_period_bd: int
    review_days_elapsed: int
    review_days_remaining: int
    review_day_number: int | None  # the BRD's "day N"; at a pause this is the first paused day
    review_due_date: date | None  # only meaningful while running
    paused_since: date | None
    cure_windows: list[CureWindowState]
    alert_tier: AlertTier
    alert_basis: str  # which clock drove the tier; see OQ-10
    deemed_withdrawal_review: bool  # FR-041
