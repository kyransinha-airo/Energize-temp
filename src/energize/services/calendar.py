"""Business-day calendar (ASM-07: a single operator calendar).

Two sources:
  * an explicit calendar (data/calendar/business_days.csv) listing every date and whether it is a
    business day. Queries outside the listed range raise, rather than silently guessing.
  * a weekday fallback (Mon-Fri minus listed holidays) for tests and early development.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta


class CalendarRangeError(ValueError):
    pass


class BusinessCalendar:
    def __init__(
        self,
        *,
        business_days: Iterable[date] | None = None,
        covered_range: tuple[date, date] | None = None,
        holidays: Iterable[date] = (),
    ) -> None:
        self._explicit = business_days is not None
        self._business = frozenset(business_days or ())
        self._holidays = frozenset(holidays)
        self._range = covered_range
        if self._explicit and covered_range is None:
            raise ValueError("an explicit calendar needs the covered date range")

    @classmethod
    def weekdays(cls, holidays: Iterable[date] = ()) -> BusinessCalendar:
        return cls(holidays=holidays)

    def is_business_day(self, d: date) -> bool:
        if self._explicit:
            assert self._range is not None
            lo, hi = self._range
            if not lo <= d <= hi:
                raise CalendarRangeError(f"{d} is outside the operator calendar ({lo}..{hi})")
            return d in self._business
        return d.weekday() < 5 and d not in self._holidays

    def next_business_day(self, d: date) -> date:
        """First business day strictly after d."""
        cur = d + timedelta(days=1)
        while not self.is_business_day(cur):
            cur += timedelta(days=1)
        return cur

    def first_business_day_on_or_after(self, d: date) -> date:
        return d if self.is_business_day(d) else self.next_business_day(d)

    def add_business_days(self, d: date, n: int) -> date:
        """The n-th business day strictly after d (n >= 0; n == 0 returns d)."""
        if n < 0:
            raise ValueError("n must be >= 0")
        cur = d
        for _ in range(n):
            cur = self.next_business_day(cur)
        return cur

    def business_days_between(self, start: date, end: date) -> int:
        """Business days in the half-open interval (start, end]. 0 when end <= start."""
        count = 0
        cur = start
        while cur < end:
            cur += timedelta(days=1)
            if self.is_business_day(cur):
                count += 1
        return count

    def iter_business_days(self, start: date, end: date) -> Iterable[date]:
        """Business days in the closed interval [start, end]."""
        cur = start
        while cur <= end:
            if self.is_business_day(cur):
                yield cur
            cur += timedelta(days=1)
