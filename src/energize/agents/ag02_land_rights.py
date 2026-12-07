"""AG-02 Land-rights agent (FR-012 to FR-015, BR-016). WBS 4.4, tools 4.4.1 to 4.4.4.

For each route parcel outside site control (FR-011), follows deed -> plat -> recorded instruments
-> releases, and classifies each recorded right as conflicting, not conflicting or unresolved.
A referenced record that cannot be retrieved makes the right unresolved, never guessed (FR-015).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from energize.agents.framework import (
    AgentOutcome,
    AgentRunner,
    AgentSpec,
    RetrievalRecorder,
    found,
    not_found,
)
from energize.domain.land import LandRightsFinding, RightClassification
from energize.repository.base import DocumentStore, NotFoundError, ReferenceData

CAPABILITY_ID = "AG-02"
PROMPT = (Path(__file__).parent / "prompts" / "ag02_land_rights.md").read_text(encoding="utf-8")


@dataclass
class LandRightsContext:
    application_id: str
    route_parcels: list[str]
    uncovered_parcels: list[str]
    route_description: str | None


@dataclass
class LandRightsTools:
    repo: ReferenceData
    docs: DocumentStore
    ctx: LandRightsContext
    missing_records: set[str] = field(default_factory=set)
    retrieved_records: set[str] = field(default_factory=set)

    # 4.4.1 route parcels and ownership
    def get_proposed_route(self) -> dict[str, Any]:
        """Return the parcels the proposed route crosses, those outside site control, and any
        route description supplied with the application."""
        data = {
            "route_parcels": self.ctx.route_parcels,
            "parcels_outside_site_control": self.ctx.uncovered_parcels,
            "route_description": self.ctx.route_description,
        }
        return found(data, [self.ctx.application_id])

    def get_parcel(self, parcel_id: str) -> dict[str, Any]:
        """Return the parcel record: owner and the deed recorded for it."""
        parcel = self.repo.get_parcel(parcel_id)
        return found(parcel.model_dump(mode="json"), [parcel_id])

    # 4.4.2 / 4.4.3 deed, plat, instrument, release
    def get_land_record(self, record_id: str) -> dict[str, Any]:
        """Retrieve a deed, plat, instrument, release or consent by record ID, with its text and
        the record IDs it references. Returns not_found if the record is not in the land index
        or its document is not in the records."""
        try:
            rec = self.repo.get_land_record(record_id)
        except NotFoundError:
            self.missing_records.add(record_id)
            return not_found(f"{record_id} is not in the land index", [record_id])
        if rec.file is None:
            self.missing_records.add(record_id)
            return not_found(
                f"{record_id} is listed in the land index but its document is not in the records",
                [record_id],
            )
        try:
            pages = self.docs.read_pages(rec.file)
        except NotFoundError:
            self.missing_records.add(record_id)
            return not_found(f"document for {record_id} could not be retrieved", [record_id])
        self.retrieved_records.add(record_id)
        return found({"record": rec.model_dump(mode="json"), "pages": pages}, [record_id])

    def find_releases(self, instrument_id: str) -> dict[str, Any]:
        """List index entries that release or reduce the given instrument. Each must still be
        retrieved with get_land_record; an entry with no document cannot be relied on."""
        rels = self.repo.list_land_records_releasing(instrument_id)
        if not rels:
            return not_found(f"no release of {instrument_id} in the land index", [instrument_id])
        return found([r.model_dump(mode="json") for r in rels], [r.record_id for r in rels])

    def all(self):
        return [self.get_proposed_route, self.get_parcel, self.get_land_record, self.find_releases]


def _validators(tools: LandRightsTools):
    def fr012_every_uncovered_parcel(
        finding: LandRightsFinding, rec: RetrievalRecorder
    ) -> list[str]:
        covered = {p.parcel_id for p in finding.parcels}
        return [
            f"FR-012: no finding for parcel {p}"
            for p in tools.ctx.uncovered_parcels
            if p not in covered
        ]

    def fr015_missing_means_unresolved(finding: LandRightsFinding, rec) -> list[str]:
        errors = []
        for parcel in finding.parcels:
            for right in parcel.rights:
                if right.right_id in tools.missing_records and (
                    right.classification != RightClassification.UNRESOLVED
                ):
                    errors.append(
                        f"FR-015: {right.right_id} could not be retrieved, so it must be unresolved"
                    )
            for link in parcel.chain:
                if link.retrieved and link.record_id not in tools.retrieved_records:
                    errors.append(f"FR-013: chain marks {link.record_id} retrieved but it was not")
                if not link.retrieved and link.record_id in tools.retrieved_records:
                    errors.append(
                        f"FR-013: chain marks {link.record_id} missing but it was retrieved"
                    )
        return errors

    return [fr012_every_uncovered_parcel, fr015_missing_means_unresolved]


def run_land_rights(
    *, runner: AgentRunner, repo: ReferenceData, docs: DocumentStore, ctx: LandRightsContext
) -> AgentOutcome:
    tools = LandRightsTools(repo=repo, docs=docs, ctx=ctx)
    spec = AgentSpec(
        capability_id=CAPABILITY_ID,
        system_prompt=PROMPT,
        output_model=LandRightsFinding,
        submit_tool_name="submit_land_rights_finding",
        submit_description="Submit the land-rights finding for every parcel. Call once.",
        validators=_validators(tools),
    )
    task = (
        f"Application {ctx.application_id}: the proposed route crosses parcels outside site "
        f"control: {', '.join(ctx.uncovered_parcels)}. Check recorded rights on each."
    )
    return runner.run(
        spec,
        task=task,
        tools=tools.all(),
        recorder=runner.new_recorder(CAPABILITY_ID),
        pin_inputs={
            "route": ctx.route_parcels,
            "uncovered": ctx.uncovered_parcels,
            "route_description": ctx.route_description,
        },
    )
