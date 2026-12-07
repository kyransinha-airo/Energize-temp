"""Test helpers. Golden-scenario figures come from BRD section 12.1 (application A-1042)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from energize.config import AppConfig
from energize.domain.common import ValueOrigin
from energize.domain.findings import DocumentExtraction, ExtractedValue
from energize.services.derived import add_derived_values

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "golden"
RECEIVED = date(2026, 3, 2)  # a Monday; any date works, the BRD gives none


def fixed_now() -> datetime:
    return datetime(2026, 3, 2, 12, 0, tzinfo=UTC)


# --- canned LLM-01 output for the golden documents --------------------------------------------


def _v(doc_id: str, doc_type: str, field: str, value: Any, page: int, quote: str) -> ExtractedValue:
    return ExtractedValue(
        doc_id=doc_id,
        document_type=doc_type,
        field=field,
        value=value,
        found=True,
        page=page,
        quote=quote,
        origin=ValueOrigin.EXTRACTED,
    )


def golden_extractions(cfg: AppConfig) -> dict[str, DocumentExtraction]:
    """What LLM-01 should return for the phase A documents, keyed by document type."""
    eq = DocumentExtraction(
        doc_id="EQ-01",
        document_type="equipment_spec",
        values=[
            _v("EQ-01", "equipment_spec", "inverter_model", "INV-1000", 2, "model INV-1000"),
            _v("EQ-01", "equipment_spec", "inverter_count", 5, 2, "Inverters: 5 units"),
            _v(
                "EQ-01", "equipment_spec", "inverter_unit_rating_mw", 1.0, 2, "rated 1.0 MW AC each"
            ),
        ],
    )
    sld = DocumentExtraction(
        doc_id="SLD-01",
        document_type="single_line_diagram",
        values=[
            _v("SLD-01", "single_line_diagram", "relay_model", "R-60", 1, "Protection relay R-60"),
            _v(
                "SLD-01",
                "single_line_diagram",
                "inverter_model",
                "INV-1000",
                1,
                "Inverters INV-1000",
            ),
        ],
    )
    sc = DocumentExtraction(
        doc_id="SC-01",
        document_type="site_control",
        values=[
            _v("SC-01", "site_control", "instrument_type", "lease", 1, "Lease agreement"),
            _v("SC-01", "site_control", "parcels_covered", ["P-17"], 1, "covering parcel P-17"),
        ],
    )
    out = {"equipment_spec": eq, "single_line_diagram": sld, "site_control": sc}
    return {k: add_derived_values(v, cfg.extraction.document_types[k]) for k, v in out.items()}


# --- scripted chat model for agent tests ------------------------------------------------------


class ScriptedChatModel(BaseChatModel):
    """Replays a fixed sequence of turns. Each turn is a list of (tool_name, args) calls, or a
    string for a final text answer. Fresh message objects are built per call, because LangGraph's
    add_messages de-duplicates by message id."""

    script: list[Any]
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        turn = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if isinstance(turn, str):
            msg = AIMessage(content=turn)
        else:
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": name,
                        "args": args,
                        "id": f"call-{self.calls}-{i}",
                        "type": "tool_call",
                    }
                    for i, (name, args) in enumerate(turn)
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kwargs):
        return self
