"""LLM-02 Letter drafting (FR-027 to FR-029). One model call, figures locked.

The model never writes a number, date or citation. It writes prose around {{TOKEN}} placeholders;
code fills the tokens from the case record unchanged (FR-028). Tokens for dates fixed at issue
(the letter date and cure window end) stay as placeholders in the draft and are filled when the
engineer approves the letter.

If the model is disabled, unavailable or returns an invalid draft, a deterministic template built
from the same facts is used instead (NFR-007), so the engineer can always finish the letter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from energize.domain.findings import LetterType
from energize.llm.pinning import PinnedOutputMissing, PinnedOutputStore, fingerprint
from energize.settings import LlmMode

CAPABILITY_ID = "LLM-02"
FALLBACK_ID = "template-fallback"
PROMPT = (Path(__file__).parent / "prompts" / "lm02_letters.md").read_text(encoding="utf-8")
TOKEN = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


class LetterFacts(BaseModel):
    """Everything a letter may state, taken from approved findings in the case record."""

    letter_type: LetterType
    tokens: dict[str, str]  # resolved now
    issue_time_tokens: list[str] = Field(default_factory=list)  # resolved at approval
    outline: list[str]  # required content, one line per item, using tokens
    based_on_finding_ids: list[str]
    deficiency_ids: list[str] = Field(default_factory=list)


class LetterDraftResponse(BaseModel):
    template_body: str = Field(description="Full letter text using {{TOKEN}} placeholders")


@dataclass
class DraftOutcome:
    template_body: str
    generated_by: str
    warnings: list[str] = field(default_factory=list)


def tokens_in(text: str) -> set[str]:
    return set(TOKEN.findall(text))


def validate_template(template: str, facts: LetterFacts) -> list[str]:
    """Every token in the outline must appear; no token may be invented."""
    allowed = set(facts.tokens) | set(facts.issue_time_tokens)
    used = tokens_in(template)
    required = set().union(*(tokens_in(line) for line in facts.outline)) if facts.outline else set()
    errors = []
    if missing := sorted(required - used):
        errors.append(f"draft omits required values: {missing}")
    if unknown := sorted(used - allowed):
        errors.append(f"draft uses unknown placeholders: {unknown}")
    return errors


def render(template: str, values: dict[str, str]) -> str:
    """Fill known tokens; leave any others in place (issue-time tokens before approval)."""
    return TOKEN.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def fallback_template(facts: LetterFacts) -> str:
    return "\n".join(facts.outline)


class LetterDrafter:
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

    def draft(self, facts: LetterFacts) -> DraftOutcome:
        if not self.enabled:
            return DraftOutcome(
                fallback_template(facts), FALLBACK_ID, [f"{CAPABILITY_ID} disabled"]
            )
        key = fingerprint(facts.model_dump(mode="json"))
        try:
            raw = self._call(key, facts)
        except PinnedOutputMissing as exc:
            return DraftOutcome(fallback_template(facts), FALLBACK_ID, [f"{exc} (replay mode)"])
        except Exception as exc:  # NFR-007
            msg = f"{CAPABILITY_ID} failed: {type(exc).__name__}: {exc}"
            return DraftOutcome(fallback_template(facts), FALLBACK_ID, [msg])
        if raw is None:
            return DraftOutcome(fallback_template(facts), FALLBACK_ID, ["no model configured"])
        template = LetterDraftResponse.model_validate(raw).template_body
        if errors := validate_template(template, facts):
            return DraftOutcome(fallback_template(facts), FALLBACK_ID, errors)
        return DraftOutcome(template, CAPABILITY_ID)

    def _call(self, key: str, facts: LetterFacts) -> dict[str, Any] | None:
        if self.mode == LlmMode.REPLAY:
            return self.pinned.get(CAPABILITY_ID, key)
        if self.model is None:
            return None
        structured = self.model.with_structured_output(LetterDraftResponse)
        placeholders = "\n".join(f"{{{{{t}}}}}" for t in [*facts.tokens, *facts.issue_time_tokens])
        result = structured.invoke(
            [
                SystemMessage(PROMPT),
                HumanMessage(
                    f"Letter type: {facts.letter_type}\n\n"
                    f"Required content (keep every placeholder):\n"
                    + "\n".join(facts.outline)
                    + f"\n\nAll available placeholders:\n{placeholders}"
                ),
            ]
        )
        raw = result.model_dump() if isinstance(result, BaseModel) else dict(result)
        self.pinned.put(CAPABILITY_ID, key, raw)
        return raw
