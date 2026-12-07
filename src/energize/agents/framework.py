"""Common ReAct agent framework for AG-01, AG-02 and AG-03 (WBS 4.1, 4.2, 4.6, 4.7).

Shape of every agent:
    agent node (model with bind_tools) <-> ToolNode(restricted tools) ... -> submit_<finding> -> END

Guarantees that hold for all three agents:
  * Each agent gets only its own tool collection (WBS 4.6).
  * Every tool call is recorded in order, with the records it touched (NFR-004), including when
    the run later fails; the partial log is kept for the engineer (NFR-007).
  * Tools return an explicit not_found status instead of raising (WBS 4.4.3, build rule 5).
  * The run ends only when the agent submits a finding through its submit tool, whose argument
    schema is the finding model, so the output is structured by construction.
  * Output validation (WBS 4.7): every cited source must have been retrieved in this run, plus
    agent-specific checks. A finding that fails validation is kept but cannot be approved as is.
  * Iteration limit, wall-clock deadline and a disable switch per agent (NFR-006).
  * Agents write only proposed findings and retrieval logs. Approvals, letters and clock changes
    stay with the workflow (WBS planning note 4).
"""

from __future__ import annotations

import functools
import inspect
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel

from energize.domain.case import RetrievalLogEntry
from energize.domain.common import SourceRef
from energize.llm.pinning import PinnedOutputMissing, PinnedOutputStore, fingerprint
from energize.repository.base import NotFoundError
from energize.settings import LlmMode

# --- tool results ----------------------------------------------------------------------------


def found(data: Any, record_ids: Sequence[str]) -> dict[str, Any]:
    return {"status": "found", "record_ids": list(record_ids), "data": data}


def not_found(message: str, record_ids: Sequence[str] = ()) -> dict[str, Any]:
    return {"status": "not_found", "record_ids": list(record_ids), "message": message}


def calculated(data: Any, calc_id: str) -> dict[str, Any]:
    return {"status": "calculated", "record_ids": [calc_id], "data": data}


# --- retrieval log ---------------------------------------------------------------------------


class RetrievalRecorder:
    def __init__(self, capability_id: str, now: Callable[[], datetime] | None = None) -> None:
        self.capability_id = capability_id
        self.entries: list[RetrievalLogEntry] = []
        self._now = now or (lambda: datetime.now(UTC))

    def record(self, tool: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        self.entries.append(
            RetrievalLogEntry(
                seq=len(self.entries) + 1,
                capability_id=self.capability_id,
                tool=tool,
                args=json.loads(json.dumps(args, default=str)),
                status=result.get("status", "error"),
                record_ids=list(result.get("record_ids", [])),
                at=self._now(),
                detail=result.get("message"),
            )
        )

    def touched_ids(self) -> set[str]:
        return {
            rid
            for e in self.entries
            if e.status in ("found", "not_found", "calculated")
            for rid in e.record_ids
        }

    def entries_for(self, tool: str) -> list[RetrievalLogEntry]:
        return [e for e in self.entries if e.tool == tool]


def bind_tool(func: Callable[..., dict[str, Any]], recorder: RetrievalRecorder) -> BaseTool:
    """Wrap a plain function as a logged LangChain tool. The function's name, signature and
    docstring become the tool's name, argument schema and description."""
    sig = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        call_args = dict(sig.bind(*args, **kwargs).arguments)
        try:
            result = func(*args, **kwargs)
        except NotFoundError as exc:
            result = not_found(str(exc))
        except Exception as exc:  # surfaced to the model and logged; the loop continues
            result = {
                "status": "error",
                "record_ids": [],
                "message": f"{type(exc).__name__}: {exc}",
            }
        recorder.record(func.__name__, call_args, result)
        return json.dumps(result, default=str)

    return StructuredTool.from_function(func=wrapper, name=func.__name__)


# --- agent spec and outcome ------------------------------------------------------------------

Validator = Callable[[BaseModel, RetrievalRecorder], list[str]]


@dataclass
class AgentSpec:
    capability_id: str
    system_prompt: str
    output_model: type[BaseModel]
    submit_tool_name: str
    submit_description: str
    validators: list[Validator] = field(default_factory=list)


class AgentOutcome(BaseModel):
    capability_id: str
    status: Literal["completed", "replayed", "disabled", "failed", "invalid_output"]
    finding: dict[str, Any] | None = None
    retrieval_log: list[RetrievalLogEntry] = []
    absent_reason: str | None = None
    validation_errors: list[str] = []


class AgentTimeout(RuntimeError):
    pass


def collect_source_refs(obj: Any) -> list[SourceRef]:
    if isinstance(obj, SourceRef):
        return [obj]
    if isinstance(obj, BaseModel):
        return [
            r for name in type(obj).model_fields for r in collect_source_refs(getattr(obj, name))
        ]
    if isinstance(obj, (list, tuple)):
        return [r for item in obj for r in collect_source_refs(item)]
    if isinstance(obj, dict):
        return [r for v in obj.values() for r in collect_source_refs(v)]
    return []


def cited_sources_were_retrieved(finding: BaseModel, recorder: RetrievalRecorder) -> list[str]:
    """Generic check: an agent may only cite what it actually retrieved or calculated."""
    touched = recorder.touched_ids()
    refs = collect_source_refs(finding)
    errors = []
    if not refs:
        errors.append("finding cites no evidence")
    for ref in refs:
        if ref.ref_id not in touched:
            errors.append(f"cites {ref.ref_id!r}, which was not retrieved in this run")
    return errors


# --- runner ----------------------------------------------------------------------------------


class AgentRunner:
    def __init__(
        self,
        *,
        model: BaseChatModel | None,
        mode: LlmMode,
        pinned: PinnedOutputStore,
        max_iterations: int,
        timeout_s: float,
        is_enabled: Callable[[str], bool],
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.model = model
        self.mode = mode
        self.pinned = pinned
        self.max_iterations = max_iterations
        self.timeout_s = timeout_s
        self.is_enabled = is_enabled
        self._now = now

    def new_recorder(self, capability_id: str) -> RetrievalRecorder:
        return RetrievalRecorder(capability_id, self._now)

    def run(
        self,
        spec: AgentSpec,
        *,
        task: str,
        tools: Sequence[Callable[..., dict[str, Any]]],
        recorder: RetrievalRecorder,
        pin_inputs: dict[str, Any],
    ) -> AgentOutcome:
        cid = spec.capability_id
        if not self.is_enabled(cid):
            return AgentOutcome(
                capability_id=cid, status="disabled", absent_reason=f"{cid} disabled"
            )

        key = fingerprint({"task": task, **pin_inputs})
        if self.mode == LlmMode.REPLAY:
            try:
                pinned = self.pinned.get(cid, key)
            except PinnedOutputMissing as exc:
                return AgentOutcome(
                    capability_id=cid, status="failed", absent_reason=f"{exc} (replay mode)"
                )
            return AgentOutcome.model_validate({**pinned, "status": "replayed"})

        if self.model is None:
            return AgentOutcome(
                capability_id=cid, status="failed", absent_reason="no model configured"
            )

        outcome = self._run_live(spec, task, tools, recorder)
        if outcome.status in ("completed", "invalid_output"):
            self.pinned.put(cid, key, outcome.model_dump(mode="json"))
        return outcome

    def _run_live(
        self,
        spec: AgentSpec,
        task: str,
        tools: Sequence[Callable[..., dict[str, Any]]],
        recorder: RetrievalRecorder,
    ) -> AgentOutcome:
        cid = spec.capability_id
        submitted: list[BaseModel] = []

        def submit(**kwargs: Any) -> str:
            submitted.append(spec.output_model.model_validate(kwargs))
            recorder.record(spec.submit_tool_name, {}, {"status": "submitted", "record_ids": []})
            return "Finding submitted."

        submit_tool = StructuredTool.from_function(
            func=submit,
            name=spec.submit_tool_name,
            description=spec.submit_description,
            args_schema=spec.output_model,
        )
        lc_tools = [bind_tool(t, recorder) for t in tools] + [submit_tool]
        assert self.model is not None
        bound = self.model.bind_tools(lc_tools)
        deadline = time.monotonic() + self.timeout_s
        system = SystemMessage(spec.system_prompt)

        def agent_node(state: MessagesState) -> dict[str, Any]:
            if time.monotonic() > deadline:
                raise AgentTimeout(f"{cid} exceeded {self.timeout_s}s")
            return {"messages": [bound.invoke([system, *state["messages"]])]}

        def after_tools(state: MessagesState) -> str:
            return END if submitted else "agent"

        graph = StateGraph(MessagesState)
        graph.add_node("agent", agent_node)
        graph.add_node("tools", ToolNode(lc_tools))
        graph.add_edge(START, "agent")
        graph.add_conditional_edges("agent", tools_condition)
        graph.add_conditional_edges("tools", after_tools, {"agent": "agent", END: END})
        app = graph.compile()

        try:
            # Each iteration is two super-steps (agent, tools); +1 for the final agent step.
            app.invoke(
                {"messages": [HumanMessage(task)]},
                config={"recursion_limit": 2 * self.max_iterations + 1},
            )
        except GraphRecursionError:
            return self._failed(cid, recorder, f"iteration limit ({self.max_iterations}) reached")
        except AgentTimeout as exc:
            return self._failed(cid, recorder, str(exc))
        except Exception as exc:  # NFR-007: leave the case completable by hand
            return self._failed(cid, recorder, f"{type(exc).__name__}: {exc}")

        if not submitted:
            return self._failed(cid, recorder, "agent stopped without submitting a finding")

        finding = submitted[-1]
        errors = cited_sources_were_retrieved(finding, recorder)
        for validator in spec.validators:
            errors.extend(validator(finding, recorder))
        return AgentOutcome(
            capability_id=cid,
            status="invalid_output" if errors else "completed",
            finding=finding.model_dump(mode="json"),
            retrieval_log=recorder.entries,
            validation_errors=errors,
        )

    @staticmethod
    def _failed(cid: str, recorder: RetrievalRecorder, reason: str) -> AgentOutcome:
        return AgentOutcome(
            capability_id=cid, status="failed", absent_reason=reason, retrieval_log=recorder.entries
        )
