"""Small numeric helpers shared by deterministic services.

Boundary rules in the BRD are inclusive ("exactly at the limit passes", "a difference exactly at
the tolerance agrees"). Floating-point noise (0.15 * 22.0 == 3.3000000000000003) must not flip
those outcomes, so comparisons are made after rounding to a fixed precision.
"""

from __future__ import annotations

PRECISION = 9  # decimal places used for comparisons
DISPLAY = 6  # decimal places used for stored/displayed values


def q(x: float) -> float:
    """Round for display and storage, so repeat runs produce identical values (NFR-001)."""
    return round(x, DISPLAY)


def at_or_below(value: float, limit: float) -> bool:
    return round(value - limit, PRECISION) <= 0


def within_tolerance(a: float, b: float, tolerance: float) -> bool:
    return round(abs(a - b) - tolerance, PRECISION) <= 0
