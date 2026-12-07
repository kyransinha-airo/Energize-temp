"""AG-03 Cure verification agent (FR-032 to FR-034, BR-012, BR-013). WBS 4.5, tools 4.5.1-4.5.4.

Judges each deficiency in the issued letter against the resubmission as cured, partly cured or
not cured, with evidence, and flags new issues the letter did not raise. Value comparisons go
through a tool that uses LLM-01 extraction on both documents and compares in code.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from energize.agents.framework import (
    AgentOutcome,
    AgentRunner,
    AgentSpec,
    RetrievalRecorder,
    calculated,
    found,
    not_found,
)
from energize.domain.application import ApplicationForm, Attachment
from energize.domain.case import Letter
from energize.domain.findings import CureVerification, Deficiency, DocumentExtraction
from energize.repository.base import DocumentStore, ReferenceData

CAPABILITY_ID = "AG-03"
PROMPT = (Path(__file__).parent / "prompts" / "ag03_cure_verification.md").read_text(
    encoding="utf-8"
)

Version = Literal["original", "resubmitted"]
# (document_type, version) -> extraction, or None when the document or extraction is absent
ExtractFn = Callable[[str, Version], DocumentExtraction | None]


@dataclass
class CureContext:
    application_id: str
    letter: Letter
    deficiencies: list[Deficiency]  # the items the issued letter raised
    original_form: ApplicationForm
    revised_form: ApplicationForm
    original_attachments: list[Attachment]
    resubmitted_attachments: list[Attachment]


@dataclass
class CureTools:
    repo: ReferenceData
    docs: DocumentStore
    ctx: CureContext
    extract: ExtractFn
    _calc_seq: int = 0

    # 4.5.1 issued letter and tariff clauses
    def get_issued_letter(self) -> dict[str, Any]:
        """Return the issued deficiency letter and the deficiencies it raised, with the tariff
        section and source documents of each."""
        data = {
            "letter_id": self.ctx.letter.letter_id,
            "body": self.ctx.letter.body,
            "deficiencies": [d.model_dump(mode="json") for d in self.ctx.deficiencies],
        }
        return found(
            data, [self.ctx.letter.letter_id, *[d.deficiency_id for d in self.ctx.deficiencies]]
        )

    def get_tariff_clause(self, section_id: str) -> dict[str, Any]:
        """Return the text of a tariff section, to judge what the clause asks for."""
        return found(
            {"section_id": section_id, "text": self.repo.get_tariff_clause(section_id)},
            [section_id],
        )

    # 4.5.2 original and revised documents
    def get_form_values(self, version: Version) -> dict[str, Any]:
        """Return the application form as originally submitted or as revised."""
        form = self.ctx.original_form if version == "original" else self.ctx.revised_form
        return found(form.model_dump(mode="json"), [f"{self.ctx.application_id}:form:{version}"])

    def _attachment(self, document_type: str, version: Version) -> Attachment | None:
        atts = (
            self.ctx.original_attachments
            if version == "original"
            else self.ctx.resubmitted_attachments
        )
        return next((a for a in atts if a.document_type == document_type), None)

    def get_document(self, document_type: str, version: Version) -> dict[str, Any]:
        """Return the text of an applicant document, original or resubmitted. A resubmission
        contains only new or replaced documents."""
        att = self._attachment(document_type, version)
        if att is None:
            return not_found(f"no {version} {document_type} document")
        phase = "a" if version == "original" else "b"
        path = self.repo.application_document_path(self.ctx.application_id, phase, att.file)
        return found({"doc_id": att.doc_id, "pages": self.docs.read_pages(path)}, [att.doc_id])

    # 4.5.3 evidence comparison
    def compare_document_field(
        self,
        field: str,
        document_type_a: str,
        version_a: Version,
        document_type_b: str,
        version_b: Version,
    ) -> dict[str, Any]:
        """Compare one stated value between two documents (e.g. relay_model in the resubmitted
        protection settings against the original single-line diagram). Values are extracted from
        each document and compared in code."""
        sides = []
        for doc_type, version in ((document_type_a, version_a), (document_type_b, version_b)):
            ex = self.extract(doc_type, version)
            if ex is None:
                return not_found(f"no extraction for {version} {doc_type}")
            v = ex.get(field)
            sides.append(
                {
                    "doc_id": ex.doc_id,
                    "document_type": doc_type,
                    "version": version,
                    "found": bool(v and v.found),
                    "value": v.value if v else None,
                    "page": v.page if v else None,
                    "quote": v.quote if v else None,
                }
            )
        a, b = sides
        same = (
            a["found"]
            and b["found"]
            and (
                " ".join(str(a["value"]).split()).casefold()
                == " ".join(str(b["value"]).split()).casefold()
            )
        )
        self._calc_seq += 1
        calc_id = f"CALC-{CAPABILITY_ID}-{self._calc_seq:02d}"
        return {
            **calculated({"field": field, "a": a, "b": b, "values_match": same}, calc_id),
            "record_ids": [calc_id, a["doc_id"], b["doc_id"]],
        }

    def all(self):
        return [
            self.get_issued_letter,
            self.get_tariff_clause,
            self.get_form_values,
            self.get_document,
            self.compare_document_field,
        ]


def _validators(ctx: CureContext):
    def fr032_every_item_judged(finding: CureVerification, rec: RetrievalRecorder) -> list[str]:
        expected = {d.deficiency_id for d in ctx.deficiencies}
        got = [i.deficiency_id for i in finding.items]
        errors = []
        if finding.letter_id != ctx.letter.letter_id:
            errors.append(f"letter_id must be {ctx.letter.letter_id}")
        if missing := sorted(expected - set(got)):
            errors.append(f"FR-032: no verdict for {missing}")
        if extra := sorted(set(got) - expected):
            errors.append(f"verdicts for deficiencies not in the letter: {extra}")
        if len(got) != len(set(got)):
            errors.append("duplicate verdicts")
        return errors

    return [fr032_every_item_judged]


def run_cure_verification(
    *,
    runner: AgentRunner,
    repo: ReferenceData,
    docs: DocumentStore,
    ctx: CureContext,
    extract: ExtractFn,
) -> AgentOutcome:
    tools = CureTools(repo=repo, docs=docs, ctx=ctx, extract=extract)
    spec = AgentSpec(
        capability_id=CAPABILITY_ID,
        system_prompt=PROMPT,
        output_model=CureVerification,
        submit_tool_name="submit_cure_verification",
        submit_description="Submit the verdict for every deficiency and any new issues. Call once.",
        validators=_validators(ctx),
    )
    task = (
        f"Application {ctx.application_id} has resubmitted in response to letter "
        f"{ctx.letter.letter_id}. Judge each deficiency it raised."
    )
    return runner.run(
        spec,
        task=task,
        tools=tools.all(),
        recorder=runner.new_recorder(CAPABILITY_ID),
        pin_inputs={
            "letter": ctx.letter.content_sha256,
            "revised_form": ctx.revised_form.model_dump(mode="json"),
            "resubmitted": [a.model_dump(mode="json") for a in ctx.resubmitted_attachments],
        },
    )
