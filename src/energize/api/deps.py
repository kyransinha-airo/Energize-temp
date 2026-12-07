"""Wiring: build the workflow and its collaborators from settings."""

from __future__ import annotations

from datetime import date

from fastapi import Request

from energize.agents.framework import AgentRunner
from energize.config import load_config
from energize.llm.client import build_chat_model
from energize.llm.lm01_extraction import DocumentExtractor
from energize.llm.lm02_letters import LetterDrafter
from energize.llm.pinning import PinnedOutputStore
from energize.repository.case_store import JsonFileCaseStore
from energize.repository.local import LocalDocumentStore, LocalRepository
from energize.settings import LlmMode, Settings
from energize.workflow.orchestrator import DemoClock, ReviewWorkflow


def build_workflow(settings: Settings, clock: DemoClock | None = None) -> ReviewWorkflow:
    clock = clock or DemoClock(date.today())
    pinned = PinnedOutputStore(settings.state_dir)
    model = build_chat_model(settings) if settings.llm_mode == LlmMode.LIVE else None
    return ReviewWorkflow(
        config=load_config(settings.config_dir),
        repo=LocalRepository(settings.data_dir),
        docs=LocalDocumentStore(settings.data_dir),
        store=JsonFileCaseStore(settings.state_dir),
        extractor=DocumentExtractor(
            model=model,
            mode=settings.llm_mode,
            pinned=pinned,
            enabled=settings.is_enabled("LLM-01"),
        ),
        drafter=LetterDrafter(
            model=model,
            mode=settings.llm_mode,
            pinned=pinned,
            enabled=settings.is_enabled("LLM-02"),
        ),
        agents=AgentRunner(
            model=model,
            mode=settings.llm_mode,
            pinned=pinned,
            max_iterations=settings.agent_max_iterations,
            timeout_s=settings.agent_timeout_s,
            is_enabled=settings.is_enabled,
            now=clock.now,
        ),
        clock=clock,
    )


def get_workflow(request: Request) -> ReviewWorkflow:
    return request.app.state.workflow
