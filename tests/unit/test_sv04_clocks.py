"""Clock tests on a Mon-Fri calendar. Receipt Mon 2026-03-02; business day 1 is Tue 03-03
(count_receipt_day: false, OQ-06), so the BRD's 'day 6' is Tue 2026-03-10."""

from datetime import date

from energize.domain.clock import AlertTier, ClockEvent, ClockEventType, ClockStatus
from energize.services.sv04_clocks import alert_tier, compute_clock
from tests.helpers import RECEIVED

ISSUE = date(2026, 3, 10)  # day 6
CURE_DUE = date(2026, 3, 31)  # 15 business days after issue
DEFS = ["DEF-MISMATCH-CR-CAPACITY", "DEF-MISSING-protection_settings", "DEF-SITECTL-P-18"]


def _clock(cfg, calendar, events, as_of):
    return compute_clock(
        received=RECEIVED,
        events=events,
        as_of=as_of,
        calendar=calendar,
        tariff=cfg.tariff,
        operator=cfg.operator,
    )


def _letter(on=ISSUE, ids=DEFS, letter_id="LTR-1"):
    return ClockEvent(
        type=ClockEventType.LETTER_ISSUED, on=on, letter_id=letter_id, opens_cure_window_for=ids
    )


def test_running_before_letter(cfg, calendar):
    s = _clock(cfg, calendar, [], date(2026, 3, 9))
    assert s.status == ClockStatus.RUNNING
    assert (s.review_days_elapsed, s.review_days_remaining, s.review_day_number) == (5, 5, 5)


def test_golden_pause_on_day_6_with_15_day_cure_window(cfg, calendar):
    """FR-038 / BR-010: issue date is the first paused day."""
    s = _clock(cfg, calendar, [_letter()], ISSUE)
    assert s.status == ClockStatus.PAUSED
    assert s.review_day_number == 6 and s.review_days_remaining == 5
    assert {w.due_date for w in s.cure_windows} == {CURE_DUE}


def test_paused_clock_does_not_consume_review_days(cfg, calendar):
    s = _clock(cfg, calendar, [_letter()], date(2026, 3, 26))
    assert s.review_days_elapsed == 5


def test_response_on_last_day_is_in_time_then_expires(cfg, calendar):
    """BR-011 boundary and FR-041 / VS-03."""
    last = _clock(cfg, calendar, [_letter()], CURE_DUE)
    assert not last.deemed_withdrawal_review
    assert last.alert_tier == AlertTier.RED  # 0 days left
    after = _clock(cfg, calendar, [_letter()], date(2026, 4, 1))
    assert after.deemed_withdrawal_review


def test_phase_b_day_12_partly_cured_keeps_clock_paused(cfg, calendar):
    """BRD 12.1 phase B: resubmission on day 12 of the cure window; one item cured. BR-012."""
    resub = date(2026, 3, 26)
    events = [
        _letter(),
        ClockEvent(type=ClockEventType.RESUBMISSION_RECEIVED, on=resub),
        ClockEvent(type=ClockEventType.CURES_RECORDED, on=resub, cures=[DEFS[0]]),
    ]
    s = _clock(cfg, calendar, events, resub)
    assert s.status == ClockStatus.PAUSED and s.review_day_number == 6
    assert len(s.cure_windows) == 2
    assert min(w.business_days_remaining for w in s.cure_windows) == 3


def test_restart_when_every_deficiency_cured(cfg, calendar):
    """FR-039: restart on the cure date; the restart day counts as running (OQ-06)."""
    cured = date(2026, 3, 26)
    events = [_letter(), ClockEvent(type=ClockEventType.ALL_CURED, on=cured)]
    s = _clock(cfg, calendar, events, cured)
    assert s.status == ClockStatus.RUNNING
    assert s.review_days_elapsed == 6 and not s.cure_windows


def test_follow_up_letter_opens_window_only_for_new_item(cfg, calendar):
    """BR-013."""
    follow_up = date(2026, 3, 27)
    events = [_letter(), _letter(on=follow_up, ids=["DEF-NEW-1"], letter_id="LTR-2")]
    s = _clock(cfg, calendar, events, follow_up)
    due = {w.deficiency_id: w.due_date for w in s.cure_windows}
    assert due[DEFS[0]] == CURE_DUE
    assert due["DEF-NEW-1"] == calendar.add_business_days(follow_up, 15)


def test_alert_tier_boundaries(cfg):
    """BR-014: exactly at a threshold takes the higher tier."""
    op = cfg.operator
    assert alert_tier(op.AMBER_DAYS + 1, op) == AlertTier.GREEN
    assert alert_tier(op.AMBER_DAYS, op) == AlertTier.AMBER
    assert alert_tier(op.RED_DAYS, op) == AlertTier.RED


def test_repeat_runs_identical(cfg, calendar):
    """NFR-001."""
    events = [_letter()]
    assert _clock(cfg, calendar, events, date(2026, 3, 20)) == _clock(
        cfg, calendar, events, date(2026, 3, 20)
    )
