"""Shared evidence and status types (WBS 1.3: common response and evidence schemas).

Every value the system shows must link to its source (NFR-003), and calculated values must be
distinguishable from generated text (NFR-005). ValueOrigin and SourceRef carry both.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = "0.1"


class Model(BaseModel):
    """Base for all domain models: reject unknown fields so contract drift fails loudly."""

    model_config = ConfigDict(extra="forbid")


class Phase(StrEnum):
    A = "A"  # first review
    B = "B"  # resubmission


class ValueOrigin(StrEnum):
    FORM = "form"  # stated on the application form (applicant-supplied, unverified)
    EXTRACTED = "extracted"  # read from a document by LLM-01, with page reference
    CALCULATED = "calculated"  # computed in code; formula and inputs are shown
    REFERENCE = "reference"  # operator record: feeder data, queue, register, land index
    GENERATED = "generated"  # model-written judgement or prose
    HUMAN = "human"  # entered or overridden by the engineer
    CONFIG = "config"  # tariff or operator configuration value


class SourceKind(StrEnum):
    DOCUMENT = "document"
    RECORD = "record"
    CALCULATION = "calculation"
    CONFIG = "config"
    TARIFF_CLAUSE = "tariff_clause"
    FORM = "form"


class SourceRef(Model):
    """Pointer from a displayed value to where it came from."""

    kind: SourceKind
    ref_id: str  # doc_id, record_id, calculation id, config key or tariff section
    page: int | None = None  # 1-based page for documents (FR-006)
    locator: str | None = None  # field name, CSV key or other precise location
    quote: str | None = None  # short verbatim excerpt supporting the value, when available


class FindingStatus(StrEnum):
    PROPOSED = "proposed"  # produced by a service, model call or agent; awaiting engineer
    APPROVED = "approved"
    OVERRIDDEN = "overridden"  # engineer replaced it; original stays visible (FR-045)
    ABSENT = "absent"  # capability disabled or failed; engineer completes by hand (NFR-006/007)
