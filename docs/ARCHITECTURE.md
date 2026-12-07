# Architecture

## Shape of the system

Energize is a workflow around one case record per application. The workflow
(`workflow/orchestrator.py`) is plain, deterministic Python with one method per BRD 5.2 step. It
calls three kinds of capability, matching BRD 5.4:

- Deterministic services SV-01 to SV-05 in `services/`. Pure functions over typed inputs: track
  and checklist, consistency, screens, clocks, case record. No model, no randomness, identical
  output on identical input (NFR-001). This is where every number shown to the engineer is
  calculated, with its formula and sources.
- Model calls LLM-01 (extraction) and LLM-02 (letters) in `llm/`. Given everything up front, they
  answer once. Code around them verifies and constrains the output: extraction quotes must appear
  on the cited page, units are converted in code, letters use placeholders that code fills from
  the case record.
- Agents AG-01 to AG-03 in `agents/`. LangGraph ReAct loops with a restricted tool set each,
  ending only when the agent submits a finding whose argument schema is the finding model.
  Rule-based parts of their reasoning (study applicability, upgrade timing, aggregate
  arithmetic, value comparison) are tools backed by code, so the model never calculates.

Agents and model calls only ever propose. Approvals, overrides, letter issue and clock events go
through SV-05 under the workflow's control (WBS planning note 4).

## Request flow, Phase A

```
A1 start_phase_a        case created, clock RECEIVED
A2 run_intake           SV-01 track + checklist
A3 run_extraction       LLM-01 per attachment (+ derived values in code)
A4 run_consistency      SV-02 deficiencies with citations; SV-01 re-check under BR-002
A5 run_land_rights      AG-02 if the route leaves site control
A6 approve / override   engineer                                   <- gate FR-016 opens
A7 draft_letter         LLM-02 from accepted findings (FR-027)
A8 issue_letter         engineer; letter frozen (FR-030)
A9   (clock)            LETTER_ISSUED: pause + cure windows
A10 run_screening       SV-03 on verified values
A11 run_study_path      AG-01 if a screen failed
A12 approve / override  engineer
```

Phase B: `receive_resubmission` (B1), `run_cure_verification` (AG-03, B2), `run_screening` again
with change marks (B3), `run_study_path` only if a result changed (B4), engineer review (B5),
follow-up or completeness letter (B6, B7), and cure and restart clock events recorded on issue
(B8).

## Gates

`workflow/gates.py` holds every rule that blocks progress, each raising `GateClosedError` with
the requirement ID, which the API turns into HTTP 409 with that ID in the body:

- FR-016: no screening before the completeness finding is approved or overridden.
- FR-027: letters draft only from accepted findings, and are re-checked at issue.
- FR-031 / BR-016 / OBJ-05: no approval letter while land rights are missing, conflicting or
  unresolved, unless the engineer overrides with a reason.
- An ABSENT finding (capability off or failed) or a finding that failed output validation cannot
  be approved as is; the engineer completes it by override with a reason (NFR-006, NFR-007).

## Evidence and traceability

Every value carries a `SourceRef` (document and page, record ID, calculation, config key or
tariff clause) and a `ValueOrigin` (form, extracted, calculated, reference, generated, human,
config) so the UI can link each value to its source (NFR-003) and style calculated values apart
from generated text (NFR-005). Agents may only cite records their own tools returned in that run;
the framework checks this for every agent (WBS 4.7). Every tool call is logged in order, with the
records it touched, including on failure (NFR-004).

## Reproducibility

- Calculations are rounded at fixed precision so boundary rules ("exactly at the limit passes")
  are not flipped by floating-point noise.
- Finding, deficiency and letter IDs are deterministic.
- The clock is computed from its event list every time, so replaying the events reproduces it.
- `ENERGIZE_LLM_MODE=live` records every model and agent output under a fingerprint of its
  inputs; `replay` returns only recorded outputs and never calls a model (NFR-002).
- `seed/<app>/phase_a.json` and `phase_b.json` hold pre-loaded case state; the reset endpoint
  restores either phase (NFR-008).

## Where things live

```
config/                tariff.yaml, operator.yaml, extraction.yaml (NFR-010)
src/energize/
  settings.py          env-driven settings, capability on/off switches
  config.py            strict typed loading of config/
  domain/              pydantic models: application, network, land, findings, clock, case
  services/            SV-01..SV-05, business calendar, numeric helpers
  llm/                 model client, pinning, LLM-01, LLM-02, prompts
  agents/              ReAct framework, AG-01..AG-03 with their tools, prompts
  repository/          ports, local file adapter, case store
  workflow/            orchestrator, gates, letter facts
  api/                 FastAPI app, routes grouped by WBS 5.x
tests/                 unit, agents (scripted model), workflow (golden scenario), api
```

## UI screens to API (for the frontend workstream, WBS 6.x)

| BRD screen | Endpoints |
| --- | --- |
| Queue and clocks | `GET /applications`, `GET /applications/{id}/clock` |
| Application review | `GET /applications/{id}`, phase-a steps, `POST .../findings/{fid}/approve|override` |
| Technical screening | `POST /applications/{id}/screening`, `POST /applications/{id}/study-path` |
| Land rights | finding of kind `land_rights` in the case record; retrieval log in `GET .../audit` |
| Correspondence | `POST /applications/{id}/letters`, `PUT .../letters/{lid}`, `POST .../letters/{lid}/issue` |
| Resubmission review | `POST /applications/{id}/phase-b/receive`, `.../phase-b/cure-verification` |
| Demo controls | `POST /demo/date`, `POST /demo/applications/{id}/reset` |

## Not in this skeleton yet

PostgreSQL schema and adapter (WBS 2.1), Blob Storage adapter (2.2), seed export tooling (2.8),
async job API for long agent runs (5.6), authentication (8.5), frontend (6.x), CI/CD and
infrastructure (8.x to 11.x), model timeout and retry settings (1.4, see OQ-12).
