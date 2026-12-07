from datetime import date

import pytest
from fastapi.testclient import TestClient

from energize.agents.framework import AgentRunner
from energize.api.main import create_app
from energize.llm.lm02_letters import LetterDrafter
from energize.llm.pinning import PinnedOutputStore
from energize.repository.case_store import InMemoryCaseStore
from energize.settings import LlmMode, Settings
from energize.workflow.orchestrator import DemoClock, ReviewWorkflow
from tests.workflow.test_golden_scenario import FakeExtractor


@pytest.fixture
def client(cfg, repo, docs, tmp_path):
    clock = DemoClock(date(2026, 3, 2))
    pinned = PinnedOutputStore(tmp_path)
    wf = ReviewWorkflow(
        config=cfg,
        repo=repo,
        docs=docs,
        store=InMemoryCaseStore(),
        extractor=FakeExtractor(cfg),
        drafter=LetterDrafter(model=None, mode=LlmMode.LIVE, pinned=pinned),
        agents=AgentRunner(
            model=None,
            mode=LlmMode.LIVE,
            pinned=pinned,
            max_iterations=5,
            timeout_s=10,
            is_enabled=lambda c: False,
            now=clock.now,
        ),
        clock=clock,
    )
    settings = Settings(state_dir=tmp_path, disabled_capabilities="AG-01,AG-02,AG-03")
    return TestClient(create_app(settings=settings, workflow=wf))


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["disabled_capabilities"] == ["AG-01", "AG-02", "AG-03"]


def test_screening_is_blocked_before_completeness_approval(client):
    """Acceptance 'Approval gate': attempt to skip -> blocked."""
    for step in ("phase-a/start", "phase-a/intake", "phase-a/extraction", "phase-a/consistency"):
        assert client.post(f"/applications/A-1042/{step}").status_code == 200
    r = client.post("/applications/A-1042/screening", json={})
    assert r.status_code == 409 and r.json()["requirement"] == "FR-016"


def test_override_without_reason_is_rejected(client):
    client.post("/applications/A-1042/phase-a/start")
    case = client.post("/applications/A-1042/phase-a/intake").json()
    fid = next(iter(case["findings"]))
    r = client.post(
        f"/applications/A-1042/findings/{fid}/override",
        json={"user": "eng", "reason": "", "replacement": {}},
    )
    assert r.status_code == 422


def test_unknown_application_is_404(client):
    assert client.post("/applications/NOPE/phase-a/start").status_code == 404
