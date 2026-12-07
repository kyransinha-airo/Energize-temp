"""Request bodies. v1 has one engineer (ASM-06); `user` is taken from the request until
authentication with Entra ID is wired in (WBS 8.5)."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from energize.domain.common import Phase
from energize.domain.findings import LetterType


class UserAction(BaseModel):
    user: str = Field(min_length=1)


class OverrideRequest(UserAction):
    reason: str = Field(min_length=1)  # FR-044
    replacement: dict[str, Any]


class DraftLetterRequest(BaseModel):
    letter_type: LetterType


class EditLetterRequest(UserAction):
    body: str


class ScreeningRequest(BaseModel):
    # Until the source of the project's fault contribution is agreed (OQ-05), the engineer can
    # enter it; without it the short-circuit screen reports not_evaluated.
    project_fault_contribution_ka: float | None = None


class DemoDateRequest(BaseModel):
    today: date


class ResetRequest(BaseModel):
    phase: Phase
