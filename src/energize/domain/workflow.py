"""Workflow stages, one per step in BRD section 5.2.

Phase A is the first review, Phase B the resubmission. HUMAN_DECISION_STAGES are the engineer
decision points (FR-042).
"""

from __future__ import annotations

from enum import StrEnum


class Stage(StrEnum):
    A1_SUBMITTED = "A1"
    A2_TRACK_AND_CHECKLIST = "A2"  # SV-01
    A3_EXTRACTION = "A3"  # LLM-01
    A4_CONSISTENCY = "A4"  # SV-02
    A5_LAND_RIGHTS = "A5"  # AG-02
    A6_COMPLETENESS_REVIEW = "A6"  # engineer
    A7_LETTER_DRAFT = "A7"  # LLM-02
    A8_LETTER_APPROVAL = "A8"  # engineer
    A9_CLOCK_PAUSED = "A9"  # SV-04
    A10_SCREENING = "A10"  # SV-03 (gated on A6 approval, FR-016)
    A11_STUDY_PATH = "A11"  # AG-01
    A12_SCREEN_OUTCOME_REVIEW = "A12"  # engineer

    B1_RESUBMITTED = "B1"
    B2_CURE_VERIFICATION = "B2"  # AG-03
    B3_RESCREEN = "B3"  # SV-03
    B4_STUDY_PATH_RERUN = "B4"  # AG-01
    B5_CURE_REVIEW = "B5"  # engineer
    B6_LETTER_DRAFT = "B6"  # LLM-02
    B7_LETTER_APPROVAL = "B7"  # engineer
    B8_CLOCK_UPDATE = "B8"  # SV-04


HUMAN_DECISION_STAGES: frozenset[Stage] = frozenset(
    {
        Stage.A6_COMPLETENESS_REVIEW,
        Stage.A8_LETTER_APPROVAL,
        Stage.A12_SCREEN_OUTCOME_REVIEW,
        Stage.B5_CURE_REVIEW,
        Stage.B7_LETTER_APPROVAL,
    }
)
