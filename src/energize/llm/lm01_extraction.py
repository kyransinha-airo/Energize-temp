"""LLM-01 Document extraction (FR-005 to FR-007). One model call per attachment, no retrieval.

The model reports what the document states, as text, with page and a verbatim quote. Code then:
  * checks the quote appears on the cited page (a cheap guard against invented values),
  * converts text to typed values and units (unit conversion is arithmetic, so it is code),
  * adds derived values such as total nameplate capacity (services/derived.py).
A value the model claims but cannot be verified is downgraded to not found with a warning, so it
surfaces as a deficiency for the engineer instead of being silently accepted (FR-007).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from energize.config import DocumentExtractionConfig, ExtractionField
from energize.domain.findings import DocumentExtraction, ExtractedValue
from energize.llm.pinning import PinnedOutputMissing, PinnedOutputStore, fingerprint
from energize.services.derived import add_derived_values
from energize.settings import LlmMode

CAPABILITY_ID = "LLM-01"
PROMPT = (Path(__file__).parent / "prompts" / "lm01_extraction.md").read_text(encoding="utf-8")


# --- model I/O schema ------------------------------------------------------------------------


class StatedValue(BaseModel):
    field: str = Field(description="Field name exactly as requested")
    found: bool = Field(description="True only if the document explicitly states this value")
    value_text: str | None = Field(None, description="The value as written, digits for numbers")
    unit_text: str | None = Field(None, description="Unit as written next to the value, if any")
    page: int | None = Field(None, description="1-based page number where the value is stated")
    quote: str | None = Field(None, description="Short verbatim excerpt containing the value")


class ExtractionResponse(BaseModel):
    values: list[StatedValue]


# --- outcome ---------------------------------------------------------------------------------


@dataclass
class ExtractionOutcome:
    extraction: DocumentExtraction | None
    absent_reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


_NUMBER = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?")
_POWER_TO_MW = {"w": 1e-6, "kw": 1e-3, "kwac": 1e-3, "mw": 1.0, "mwac": 1.0}


def _parse_number(text: str) -> float | None:
    m = _NUMBER.search(text)
    return float(m.group(0).replace(",", "")) if m else None


def _convert(
    value: float, unit_text: str | None, target_unit: str | None
) -> tuple[float, str | None]:
    """Convert power units to the configured unit. Returns (value, warning)."""
    if not target_unit or not unit_text:
        return value, None
    src = re.sub(r"[^a-z]", "", unit_text.casefold())
    tgt = re.sub(r"[^a-z]", "", target_unit.casefold())
    if src == tgt:
        return value, None
    if src in _POWER_TO_MW and tgt == "mw":
        return value * _POWER_TO_MW[src], None
    return value, f"unit {unit_text!r} not converted to {target_unit!r}"


def _typed_value(spec: ExtractionField, sv: StatedValue) -> tuple[Any, str | None]:
    text = (sv.value_text or "").strip()
    if spec.type == "string":
        return text, None
    if spec.type == "string_list":
        parts = re.split(r"\s*(?:,|;|\band\b)\s*", text)
        return [p.strip() for p in parts if p.strip()], None
    if spec.type == "date":
        return text, None  # kept as stated; parse where a rule needs it
    number = _parse_number(text)
    if number is None:
        return None, f"{spec.name}: {text!r} is not a number"
    if spec.type == "integer":
        if number != int(number):
            return None, f"{spec.name}: {text!r} is not a whole number"
        return int(number), None
    return _convert(number, sv.unit_text, spec.unit)


def to_extraction(
    *,
    doc_id: str,
    document_type: str,
    response: ExtractionResponse,
    pages: list[str],
    cfg: DocumentExtractionConfig,
) -> tuple[DocumentExtraction, list[str]]:
    warnings: list[str] = []
    by_field: dict[str, StatedValue] = {}
    for sv in response.values:
        if sv.field in by_field:
            warnings.append(f"duplicate field {sv.field!r} ignored")
            continue
        by_field[sv.field] = sv
    unknown = set(by_field) - {f.name for f in cfg.fields}
    if unknown:
        warnings.append(f"unrequested fields ignored: {sorted(unknown)}")

    values: list[ExtractedValue] = []
    for spec in cfg.fields:
        sv = by_field.get(spec.name)
        not_found = ExtractedValue(
            doc_id=doc_id,
            document_type=document_type,
            field=spec.name,
            value=None,
            unit=spec.unit,
            found=False,
        )
        if sv is None:
            warnings.append(f"{spec.name}: not reported by the model; treated as not found")
            values.append(not_found)
            continue
        if not sv.found:
            values.append(not_found)
            continue
        ok_page = sv.page is not None and 1 <= sv.page <= len(pages)
        if not (ok_page and sv.quote and sv.value_text):
            warnings.append(f"{spec.name}: claimed found without page, quote or value; not found")
            values.append(not_found)
            continue
        if _norm(sv.quote) not in _norm(pages[sv.page - 1]):  # type: ignore[operator]
            warnings.append(f"{spec.name}: quote not on page {sv.page}; treated as not found")
            values.append(not_found)
            continue
        value, problem = _typed_value(spec, sv)
        if problem:
            warnings.append(problem)
        if value is None:
            values.append(not_found)
            continue
        values.append(
            ExtractedValue(
                doc_id=doc_id,
                document_type=document_type,
                field=spec.name,
                value=value,
                unit=spec.unit,
                found=True,
                page=sv.page,
                quote=sv.quote,
            )
        )

    extraction = DocumentExtraction(doc_id=doc_id, document_type=document_type, values=values)
    return add_derived_values(extraction, cfg), warnings


def _render_pages(pages: list[str]) -> str:
    return "\n\n".join(f"--- Page {i} ---\n{text}" for i, text in enumerate(pages, start=1))


def _render_fields(cfg: DocumentExtractionConfig) -> str:
    lines = []
    for f in cfg.fields:
        unit = f" (unit: {f.unit})" if f.unit else ""
        lines.append(f"- {f.name} [{f.type}]{unit}: {f.description}")
    return "\n".join(lines)


class DocumentExtractor:
    def __init__(
        self,
        *,
        model: BaseChatModel | None,
        mode: LlmMode,
        pinned: PinnedOutputStore,
        enabled: bool = True,
    ) -> None:
        self.model = model
        self.mode = mode
        self.pinned = pinned
        self.enabled = enabled

    def extract(
        self, *, doc_id: str, document_type: str, pages: list[str], cfg: DocumentExtractionConfig
    ) -> ExtractionOutcome:
        if not self.enabled:
            return ExtractionOutcome(None, f"{CAPABILITY_ID} disabled")
        key = fingerprint(
            {"doc_type": document_type, "fields": cfg.model_dump(mode="json"), "pages": pages}
        )
        try:
            raw = self._call(key, cfg, pages)
        except PinnedOutputMissing as exc:
            return ExtractionOutcome(None, f"{exc} (replay mode)")
        except Exception as exc:  # NFR-007: any model failure leaves the step to the engineer
            return ExtractionOutcome(None, f"{CAPABILITY_ID} failed: {type(exc).__name__}: {exc}")
        if raw is None:
            return ExtractionOutcome(None, "no model configured")
        response = ExtractionResponse.model_validate(raw)
        extraction, warnings = to_extraction(
            doc_id=doc_id, document_type=document_type, response=response, pages=pages, cfg=cfg
        )
        return ExtractionOutcome(extraction, None, warnings)

    def _call(
        self, key: str, cfg: DocumentExtractionConfig, pages: list[str]
    ) -> dict[str, Any] | None:
        if self.mode == LlmMode.REPLAY:
            return self.pinned.get(CAPABILITY_ID, key)
        if self.model is None:
            return None
        structured = self.model.with_structured_output(ExtractionResponse)
        result = structured.invoke(
            [
                SystemMessage(PROMPT),
                HumanMessage(
                    f"Fields to report:\n{_render_fields(cfg)}\n\nDocument:\n{_render_pages(pages)}"
                ),
            ]
        )
        raw = result.model_dump() if isinstance(result, BaseModel) else dict(result)
        self.pinned.put(CAPABILITY_ID, key, raw)
        return raw
