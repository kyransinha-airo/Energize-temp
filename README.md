# Energize POC (UC10)

Interconnection and easement application review for a network operator. Energize checks a
connection application for completeness against the tariff, runs the technical screens on
verified values, works out the next step when a screen fails, checks land rights on the proposed
route, drafts letters, verifies resubmissions and tracks the statutory review clocks. The
interconnection engineer approves or overrides every finding and every letter. Nothing leaves the
demonstration environment.

This repository is the foundation for the build: the domain model, the five deterministic
services implemented against the BRD's rules, the two model calls with their guardrails, a common
LangGraph ReAct framework with the three agents and their tools, the Phase A and Phase B workflow
with its approval gates, and a FastAPI backend. All of it runs and is tested without a model,
using the BRD's golden scenario (application A-1042) as the test fixture.

Source documents: BRD v1.0, one-page scope brief v1.0, WBS tracker, As-Is and To-Be process
images (UC10). Where they disagree or leave something undefined, see `docs/OPEN_QUESTIONS.md`
before building on that area.

## Quick start

Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                              # 61 tests, no model or network needed
ruff check src tests
```

Run the API against the small test fixture until the mock data pack arrives:

```bash
# bash
export ENERGIZE_DATA_DIR=tests/fixtures/golden
# PowerShell
$env:ENERGIZE_DATA_DIR = "tests/fixtures/golden"

uvicorn energize.api.main:create_app --factory --reload
# then open http://127.0.0.1:8000/docs
```

Settings are environment variables prefixed `ENERGIZE_`; see `.env.example`. With no model
configured (the default), extraction and agent steps record an ABSENT finding that the engineer
completes by hand, and letters fall back to a deterministic template. To use a model, install the
provider extra (for example `pip install -e ".[azure-openai]"`), set `ENERGIZE_LLM_MODEL`,
`ENERGIZE_LLM_PROVIDER` and `ENERGIZE_LLM_MODE=live`, plus the provider's own credential
variables.

## How the BRD capabilities map to code

| ID | Capability | Built as | Module |
| --- | --- | --- | --- |
| SV-01 | Track and checklist | code | `services/sv01_track.py` |
| LLM-01 | Document extraction | model call | `llm/lm01_extraction.py` |
| SV-02 | Consistency check | code | `services/sv02_consistency.py` |
| SV-03 | Technical screens | code | `services/sv03_screens.py` |
| AG-01 | Study path | agent | `agents/ag01_study_path.py` |
| AG-02 | Land rights | agent | `agents/ag02_land_rights.py` |
| LLM-02 | Letter drafting | model call | `llm/lm02_letters.py` |
| AG-03 | Cure verification | agent | `agents/ag03_cure_verification.py` |
| SV-04 | Review clocks | code | `services/sv04_clocks.py` |
| SV-05 | Case record and audit | code | `services/sv05_case_record.py` |

The workflow that sequences them, one method per BRD 5.2 step, is `workflow/orchestrator.py`;
the approval gates are in `workflow/gates.py`. Design notes are in `docs/ARCHITECTURE.md` and the
requirement-by-requirement status is in `docs/TRACEABILITY.md`.

## Ground rules the code enforces

These come from the BRD's governing principle and the one-pager's build rules, and each has a
test:

1. No screening until the engineer has approved the completeness finding (FR-016).
2. Screens use verified values, not unchecked form values (BR-002, FR-017).
3. Every displayed value carries its source: document and page, record, calculation or config.
4. Calculated values never come from a model. Extraction reports what a document states and code
   does the arithmetic; agents call calculation tools; letters use placeholders filled from the
   case record.
5. Agents log every retrieval, may only cite what they retrieved, and report missing evidence as
   unresolved rather than guessing.
6. Letters draft only from approved findings and freeze on approval.
7. No approval letter while land rights are conflicting or unresolved, unless overridden with a
   reason.
8. Each phase can start from a pre-loaded state, and approved model and agent outputs can be
   replayed without calling a model.
9. Tariff tracks, documents, screens, limits and periods are configuration (`config/`), not code.

## Configuration

`config/tariff.yaml` holds tracks, required documents, consistency rules, screens and tariff
parameters; `config/operator.yaml` holds operator-practice values; `config/extraction.yaml` lists
the fields LLM-01 reads per document type. Values stated in the BRD are marked [BRD]; values no
source document gives are marked [PLACEHOLDER] and must be agreed before the demo
(SHORT_CIRCUIT_FACTOR, VALUE_TOLERANCE, AMBER_DAYS, RED_DAYS, tariff section IDs). The loader is
strict, so a typo or an unknown reference fails at startup.

## Mock data

The mock data pack is being produced separately. `docs/DATA_CONTRACT.md` describes the layout
this code reads, as a proposal to reconcile with that work; only `repository/local.py` needs to
change if the format differs. `tests/fixtures/golden/` is a minimal worked example of the
contract built from the BRD's A-1042 figures, used by the tests. It is not the demo data.

## What is deliberately not here yet

PostgreSQL and Blob Storage adapters (WBS 2.1, 2.2), seed export tooling (2.8), async job
endpoints for long agent runs (5.6), authentication (8.5), the frontend (6.x), CI/CD and Azure
infrastructure (8.x to 11.x), and provider-specific model timeouts and retries (1.4). The
repository and case store are behind small protocols so the database and storage adapters slot
in without touching services or agents.

## Repository layout

```
config/            tariff, operator and extraction configuration
docs/              architecture, traceability, data contract, open questions
data/              drop folder for the mock data pack (git-ignored)
src/energize/      application code (domain, services, llm, agents, repository, workflow, api)
tests/             unit, agents (scripted model), workflow (golden scenario), api
```
