"""Agent framework behaviour with a scripted model (no real model is called).

The AG-02 script walks the BRD 12.1 land-records chain: deed -> plat PL-331 -> pipeline easement
INS-5520 -> a partial release that is listed in the index but missing from the records.
"""

from energize.agents.ag02_land_rights import LandRightsContext, run_land_rights
from energize.agents.framework import AgentRunner
from energize.llm.pinning import PinnedOutputStore
from energize.settings import LlmMode
from tests.helpers import ScriptedChatModel, fixed_now

CTX = LandRightsContext(
    application_id="A-1042",
    route_parcels=["P-17", "P-18"],
    uncovered_parcels=["P-18"],
    route_description="inside the northern 20 m",
)


def _ref(rid):
    return {"kind": "record", "ref_id": rid}


def _finding(release_classification="unresolved", cite_unretrieved=False):
    evidence = [_ref("INS-5520"), _ref("PL-331")] + ([_ref("INS-9999")] if cite_unretrieved else [])
    return {
        "parcels": [
            {
                "parcel_id": "P-18",
                "chain": [
                    {"record_id": "DEED-P18", "record_type": "deed", "retrieved": True},
                    {
                        "record_id": "PL-331",
                        "record_type": "plat",
                        "retrieved": True,
                        "cited_by": "DEED-P18",
                    },
                    {
                        "record_id": "INS-5520",
                        "record_type": "instrument",
                        "retrieved": True,
                        "cited_by": "PL-331",
                    },
                    {
                        "record_id": "REL-5520-A",
                        "record_type": "release",
                        "retrieved": False,
                        "cited_by": "INS-5520",
                    },
                ],
                "rights": [
                    {
                        "right_id": "INS-5520",
                        "classification": "conflicting",
                        "reasoning": "Route runs inside the easement strip.",
                        "evidence": evidence,
                    },
                    {
                        "right_id": "REL-5520-A",
                        "classification": release_classification,
                        "reasoning": "Release listed but document missing.",
                        "evidence": [_ref("REL-5520-A")],
                    },
                ],
                "summary": "Route inside easement INS-5520; partial release not in records.",
            }
        ]
    }


GOLDEN_WALK = [
    [("get_proposed_route", {})],
    [("get_parcel", {"parcel_id": "P-18"})],
    [("get_land_record", {"record_id": "DEED-P18"})],
    [("get_land_record", {"record_id": "PL-331"})],
    [("get_land_record", {"record_id": "INS-5520"})],
    [("find_releases", {"instrument_id": "INS-5520"})],
    [("get_land_record", {"record_id": "REL-5520-A"})],
]


def _runner(model, tmp_path, mode=LlmMode.LIVE, disabled=()):
    return AgentRunner(
        model=model,
        mode=mode,
        pinned=PinnedOutputStore(tmp_path),
        max_iterations=12,
        timeout_s=30,
        is_enabled=lambda cid: cid not in disabled,
        now=fixed_now,
    )


def test_golden_land_rights_walk_completes_with_ordered_log(repo, docs, tmp_path):
    model = ScriptedChatModel(script=[*GOLDEN_WALK, [("submit_land_rights_finding", _finding())]])
    out = run_land_rights(runner=_runner(model, tmp_path), repo=repo, docs=docs, ctx=CTX)
    assert out.status == "completed", out.validation_errors
    tools = [e.tool for e in out.retrieval_log]
    assert tools[:7] == [t[0][0] for t in GOLDEN_WALK]  # NFR-004: order kept
    missing = out.retrieval_log[6]
    assert missing.status == "not_found" and missing.record_ids == ["REL-5520-A"]  # FR-015 input


def test_missing_release_must_be_unresolved(repo, docs, tmp_path):
    """FR-015: a right whose record could not be retrieved cannot be classified otherwise."""
    model = ScriptedChatModel(
        script=[
            *GOLDEN_WALK,
            [("submit_land_rights_finding", _finding(release_classification="not_conflicting"))],
        ]
    )
    out = run_land_rights(runner=_runner(model, tmp_path), repo=repo, docs=docs, ctx=CTX)
    assert out.status == "invalid_output"
    assert any("FR-015" in e for e in out.validation_errors)


def test_citing_unretrieved_record_is_rejected(repo, docs, tmp_path):
    model = ScriptedChatModel(
        script=[*GOLDEN_WALK, [("submit_land_rights_finding", _finding(cite_unretrieved=True))]]
    )
    out = run_land_rights(runner=_runner(model, tmp_path), repo=repo, docs=docs, ctx=CTX)
    assert out.status == "invalid_output"
    assert any("INS-9999" in e for e in out.validation_errors)


def test_disabled_agent_reports_absent(repo, docs, tmp_path):
    """NFR-006."""
    out = run_land_rights(
        runner=_runner(None, tmp_path, disabled={"AG-02"}), repo=repo, docs=docs, ctx=CTX
    )
    assert out.status == "disabled" and out.finding is None


def test_iteration_limit_fails_gracefully_with_partial_log(repo, docs, tmp_path):
    """NFR-007: a runaway loop ends as a failure the engineer can complete by hand."""
    model = ScriptedChatModel(script=[[("get_parcel", {"parcel_id": "P-18"})]])
    out = run_land_rights(runner=_runner(model, tmp_path), repo=repo, docs=docs, ctx=CTX)
    assert out.status == "failed" and "iteration limit" in out.absent_reason
    assert out.retrieval_log  # partial log kept


def test_replay_mode_reproduces_pinned_output_without_a_model(repo, docs, tmp_path):
    """NFR-002."""
    model = ScriptedChatModel(script=[*GOLDEN_WALK, [("submit_land_rights_finding", _finding())]])
    live = run_land_rights(runner=_runner(model, tmp_path), repo=repo, docs=docs, ctx=CTX)
    replay = run_land_rights(
        runner=_runner(None, tmp_path, mode=LlmMode.REPLAY), repo=repo, docs=docs, ctx=CTX
    )
    assert replay.status == "replayed"
    assert replay.finding == live.finding
    assert [e.tool for e in replay.retrieval_log] == [e.tool for e in live.retrieval_log]
