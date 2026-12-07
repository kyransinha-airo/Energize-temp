"""AG-01 Study path agent (FR-021 to FR-025, BR-008, BR-009). WBS 4.3, tools 4.3.1 to 4.3.5.

Runs when any screen fails. Retrieves queue status and correspondence, earlier study reports and
planned upgrades, then recommends supplemental review, an export-limited option or full study.

Rule-based parts are tools, not model judgement: study applicability (BR-008), upgrade timing
(BR-009) and every aggregate calculation (build rule 4). The no-study case (FR-025) is decided in
code before any model call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from energize.agents.framework import (
    AgentOutcome,
    AgentRunner,
    AgentSpec,
    RetrievalRecorder,
    bind_tool,
    calculated,
    found,
    not_found,
)
from energize.config import TariffConfig
from energize.domain.common import SourceKind, SourceRef
from energize.domain.findings import (
    ScreeningRun,
    ScreenOutcome,
    StudyPath,
    StudyPathRecommendation,
)
from energize.repository.base import DocumentStore, ReferenceData
from energize.services.numeric import q
from energize.services.sv03_screens import ScreeningCapacity, aggregate_generation, queue_ahead

CAPABILITY_ID = "AG-01"
PROMPT = (Path(__file__).parent / "prompts" / "ag01_study_path.md").read_text(encoding="utf-8")


@dataclass
class StudyPathContext:
    application_id: str
    line_section_id: str
    requested_in_service_date: date
    screening: ScreeningRun
    screening_finding_id: str
    capacity: ScreeningCapacity


@dataclass
class StudyPathTools:
    repo: ReferenceData
    docs: DocumentStore
    tariff: TariffConfig
    ctx: StudyPathContext
    # Side records used by validators
    applicability: dict[str, bool] = field(default_factory=dict)
    upgrade_counts: dict[str, bool] = field(default_factory=dict)
    calc_project_mw: list[float] = field(default_factory=list)
    _calc_seq: int = 0

    def _ahead(self):
        return queue_ahead(
            self.repo.list_queue(),
            application_id=self.ctx.application_id,
            line_section_id=self.ctx.line_section_id,
        )

    # 4.3.1 queue and project history
    def get_failed_screens(self) -> dict[str, Any]:
        """Return the failed screen results (formula, inputs, values) that triggered this review."""
        failed = [
            r.model_dump(mode="json")
            for r in self.ctx.screening.results
            if r.outcome == ScreenOutcome.FAIL
        ]
        return found(failed, [self.ctx.screening_finding_id])

    def get_queue_ahead(self) -> dict[str, Any]:
        """List every project ahead of the applicant in the queue on the same line section, with
        current status, capacity and the date it entered the queue."""
        ahead = self._ahead()
        data = [p.model_dump(mode="json") for p in ahead]
        return found(data, [p.queue_id for p in ahead]) if ahead else not_found("no projects ahead")

    def get_queue_status_history(self, queue_id: str) -> dict[str, Any]:
        """Return the dated status changes recorded for one queue project."""
        events = self.repo.get_queue_status_history(queue_id)
        if not events:
            return not_found(f"no status history for {queue_id}", [queue_id])
        return found([e.model_dump(mode="json") for e in events], [queue_id])

    # 4.3.2 correspondence
    def list_queue_correspondence(self, queue_id: str) -> dict[str, Any]:
        """List letters and requests on file for one queue project (e.g. withdrawal requests)."""
        items = self.repo.list_queue_correspondence(queue_id)
        if not items:
            return not_found(f"no correspondence for {queue_id}", [queue_id])
        return found([c.model_dump(mode="json") for c in items], [c.doc_id for c in items])

    def read_correspondence(self, doc_id: str) -> dict[str, Any]:
        """Read the text of one correspondence document, page by page."""
        meta = self.repo.get_correspondence(doc_id)
        pages = self.docs.read_pages(meta.file)
        return found({"meta": meta.model_dump(mode="json"), "pages": pages}, [doc_id])

    # 4.3.3 study reports
    def search_study_reports(self) -> dict[str, Any]:
        """List earlier study reports that cover the applicant's line section."""
        studies = self.repo.list_study_reports(self.ctx.line_section_id)
        if not studies:
            return not_found(f"no study report covers {self.ctx.line_section_id}")
        return found([s.model_dump(mode="json") for s in studies], [s.study_id for s in studies])

    def read_study_report(self, study_id: str) -> dict[str, Any]:
        """Read the text of one study report, page by page."""
        meta = self.repo.get_study_report(study_id)
        pages = self.docs.read_pages(meta.file)
        return found({"meta": meta.model_dump(mode="json"), "pages": pages}, [study_id])

    def check_study_applicability(self, study_id: str) -> dict[str, Any]:
        """BR-008: a study applies only if it covers this line section and no queue-ahead change
        has occurred on or after its date. Returns the changes that make it not applicable."""
        study = self.repo.get_study_report(study_id)
        same_section = study.line_section_id == self.ctx.line_section_id
        changes = []
        for p in self._ahead():
            if p.entered_queue_date >= study.study_date:
                changes.append(
                    {
                        "queue_id": p.queue_id,
                        "date": p.entered_queue_date.isoformat(),
                        "change": "entered queue",
                    }
                )
            for ev in self.repo.get_queue_status_history(p.queue_id):
                if ev.effective_date >= study.study_date and ev.status != "entered":
                    changes.append(
                        {
                            "queue_id": p.queue_id,
                            "date": ev.effective_date.isoformat(),
                            "change": f"status {ev.status}",
                        }
                    )
        applicable = same_section and not changes
        self.applicability[study_id] = applicable
        data = {
            "study_id": study_id,
            "study_date": study.study_date.isoformat(),
            "covers_line_section": same_section,
            "applicable": applicable,
            "queue_changes_on_or_after_study_date": changes,
        }
        return found(data, [study_id, *sorted({c["queue_id"] for c in changes})])

    # 4.3.4 planned upgrades
    def get_planned_upgrades(self) -> dict[str, Any]:
        """List planned upgrades on the applicant's line section with in-service dates."""
        ups = self.repo.list_planned_upgrades(self.ctx.line_section_id)
        if not ups:
            return not_found(f"no planned upgrades on {self.ctx.line_section_id}")
        return found([u.model_dump(mode="json") for u in ups], [u.upgrade_id for u in ups])

    def check_upgrade_timing(self, upgrade_id: str) -> dict[str, Any]:
        """BR-009: an upgrade counts only if in service on or before the applicant's requested
        in-service date."""
        up = self.repo.get_planned_upgrade(upgrade_id)
        counts = up.planned_in_service_date <= self.ctx.requested_in_service_date
        self.upgrade_counts[upgrade_id] = counts
        return found(
            {
                "upgrade_id": upgrade_id,
                "planned_in_service_date": up.planned_in_service_date.isoformat(),
                "requested_in_service_date": self.ctx.requested_in_service_date.isoformat(),
                "counts_toward_recommendation": counts,
            },
            [upgrade_id],
        )

    # calculation (build rule 4)
    def calculate_aggregate(
        self,
        exclude_queue_ids: list[str] | None = None,
        project_mw: float | None = None,
        compare_to_mw: float | None = None,
    ) -> dict[str, Any]:
        """Calculate aggregate generation on the line section. Optionally exclude queue projects
        (what-if), replace the project's capacity with an export limit (project_mw), and compare
        the total with a figure such as a study's hosting capacity (compare_to_mw).
        Use this for every number in the recommendation; do not calculate yourself."""
        self._calc_seq += 1
        calc_id = f"CALC-{CAPABILITY_ID}-{self._calc_seq:02d}"
        mw = self.ctx.capacity.value_mw if project_mw is None else project_mw
        if project_mw is not None:
            self.calc_project_mw.append(project_mw)
        agg = aggregate_generation(
            project_mw=mw,
            project_sources=self.ctx.capacity.sources,
            project_verified=self.ctx.capacity.verified,
            existing=self.repo.list_existing_generation(self.ctx.line_section_id),
            ahead=self._ahead(),
            counted_statuses=self.tariff.queue.counted_statuses,
            exclude_queue_ids=exclude_queue_ids or [],
        )
        data: dict[str, Any] = {
            "calc_id": calc_id,
            "project_mw": q(mw),
            "excluded_queue_ids": exclude_queue_ids or [],
            "other_generation_mw": agg.other_generation_mw,
            "aggregate_mw": agg.total_mw,
            "components": [{"name": i.name, "mw": i.value} for i in agg.inputs],
        }
        if compare_to_mw is not None:
            data["compare_to_mw"] = compare_to_mw
            data["at_or_below"] = agg.total_mw <= compare_to_mw + 1e-9
            data["headroom_mw"] = q(compare_to_mw - agg.total_mw)
        return calculated(data, calc_id)

    def all(self):
        return [
            self.get_failed_screens,
            self.get_queue_ahead,
            self.get_queue_status_history,
            self.list_queue_correspondence,
            self.read_correspondence,
            self.search_study_reports,
            self.read_study_report,
            self.check_study_applicability,
            self.get_planned_upgrades,
            self.check_upgrade_timing,
            self.calculate_aggregate,
        ]


def _validators(tools: StudyPathTools):
    def fr025_no_study_means_full_study(finding, rec: RetrievalRecorder) -> list[str]:
        searches = rec.entries_for("search_study_reports")
        if not searches:
            return ["did not search study reports for the line section"]
        if all(e.status == "not_found" for e in searches) and finding.path != StudyPath.FULL_STUDY:
            return ["FR-025: no earlier study covers the section, so the path must be full study"]
        return []

    def export_limit_from_calculation(finding, rec) -> list[str]:
        if finding.export_limit_mw is None:
            return []
        if any(abs(finding.export_limit_mw - mw) < 1e-9 for mw in tools.calc_project_mw):
            return []
        return ["export_limit_mw was not produced by calculate_aggregate (build rule 4)"]

    def fr024_qualify_non_applicable_evidence(finding, rec) -> list[str]:
        qualified = {r.ref_id for qual in finding.qualifications for r in qual.evidence}
        cited = {r.ref_id for r in finding.evidence}
        errors = []
        for study_id, ok in tools.applicability.items():
            if not ok and study_id in cited and study_id not in qualified:
                errors.append(
                    f"FR-024: {study_id} is not applicable (BR-008) but no qualification says so"
                )
        for up_id, counts in tools.upgrade_counts.items():
            if not counts and up_id in cited and up_id not in qualified:
                errors.append(
                    f"BR-009: {up_id} arrives after the requested date but is not qualified"
                )
        return errors

    return [
        fr025_no_study_means_full_study,
        export_limit_from_calculation,
        fr024_qualify_non_applicable_evidence,
    ]


def run_study_path(
    *,
    runner: AgentRunner,
    repo: ReferenceData,
    docs: DocumentStore,
    tariff: TariffConfig,
    ctx: StudyPathContext,
) -> AgentOutcome:
    if not runner.is_enabled(CAPABILITY_ID):
        return AgentOutcome(
            capability_id=CAPABILITY_ID,
            status="disabled",
            absent_reason=f"{CAPABILITY_ID} disabled",
        )
    tools = StudyPathTools(repo=repo, docs=docs, tariff=tariff, ctx=ctx)
    recorder = runner.new_recorder(CAPABILITY_ID)

    # FR-025 / VS-05 decided in code: no earlier study on the section means full study.
    bind_tool(tools.search_study_reports, recorder).invoke({})
    if recorder.entries[-1].status == "not_found":
        recommendation = StudyPathRecommendation(
            path=StudyPath.FULL_STUDY,
            rationale=(
                f"No earlier study covers {ctx.line_section_id}; full study required (FR-025)."
            ),
            qualifications=[],
            evidence=[
                SourceRef(
                    kind=SourceKind.RECORD,
                    ref_id="studies/index.csv",
                    locator=f"line_section_id={ctx.line_section_id}",
                )
            ],
        )
        return AgentOutcome(
            capability_id=CAPABILITY_ID,
            status="completed",
            finding=recommendation.model_dump(mode="json"),
            retrieval_log=recorder.entries,
        )

    spec = AgentSpec(
        capability_id=CAPABILITY_ID,
        system_prompt=PROMPT,
        output_model=StudyPathRecommendation,
        submit_tool_name="submit_study_path_finding",
        submit_description="Submit the study-path recommendation with its evidence. Call once.",
        validators=_validators(tools),
    )
    task = (
        f"Application {ctx.application_id} on line section {ctx.line_section_id} failed one or "
        f"more screens. Requested in-service date: {ctx.requested_in_service_date.isoformat()}. "
        "Investigate and recommend a study path."
    )
    pin_inputs = {
        "screening": ctx.screening.model_dump(mode="json"),
        "capacity": ctx.capacity.value_mw,
    }
    return runner.run(spec, task=task, tools=tools.all(), recorder=recorder, pin_inputs=pin_inputs)
