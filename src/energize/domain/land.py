"""Land records and the AG-02 land-rights finding (FR-012 to FR-015)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from energize.domain.common import Model, SourceRef


class LandRecordType(StrEnum):
    DEED = "deed"
    PLAT = "plat"
    INSTRUMENT = "instrument"  # e.g. an easement
    RELEASE = "release"  # ends or reduces an instrument
    CONSENT = "consent"


class LandRecord(Model):
    """One row of the land index. file is None when the index references a record that is not
    in the records (the BRD's missing partial release); retrieval then reports not_found."""

    record_id: str
    record_type: LandRecordType
    parcel_id: str | None = None
    references: list[str] = []  # record IDs this record cites (deed -> plat -> instrument)
    releases_record_id: str | None = None  # for releases: the instrument released
    recorded_date: date | None = None
    file: str | None = None


class Parcel(Model):
    parcel_id: str
    owner: str
    deed_id: str | None = None


class RightClassification(StrEnum):
    CONFLICTING = "conflicting"
    NOT_CONFLICTING = "not_conflicting"
    UNRESOLVED = "unresolved"  # FR-015: a referenced instrument could not be retrieved


class ChainLink(Model):
    record_id: str
    record_type: LandRecordType
    retrieved: bool
    cited_by: str | None = None  # record that pointed the agent here
    source: SourceRef | None = None


class RightAssessment(Model):
    right_id: str  # the instrument or release being judged
    classification: RightClassification
    reasoning: str
    evidence: list[SourceRef]


class ParcelLandRightsFinding(Model):
    parcel_id: str
    chain: list[ChainLink]  # FR-013: instrument chain as retrieved
    rights: list[RightAssessment]  # FR-014
    summary: str


class LandRightsFinding(Model):
    """AG-02 output across every parcel identified under FR-011."""

    parcels: list[ParcelLandRightsFinding]

    @property
    def blocks_approval_letter(self) -> bool:
        """BR-016: any conflicting or unresolved right blocks an approval letter."""
        return any(
            r.classification in (RightClassification.CONFLICTING, RightClassification.UNRESOLVED)
            for p in self.parcels
            for r in p.rights
        )
