# Requirement traceability

Status key: Tested = implemented with an automated test; Built = implemented, not yet tested
end to end (usually needs a live model); Partial = some of it; Data = depends on the mock data
or the UI rather than backend code; Not yet = not started.

## Functional requirements

| ID | Where | Status | Test |
| --- | --- | --- | --- |
| FR-001 | services/sv01_track.py `assign_track` | Tested | unit/test_sv01_track.py |
| FR-002, FR-003 | sv01_track.py `build_checklist` | Tested | unit/test_sv01_track.py |
| FR-004 | sv01_track.py (no or several matches) | Tested | unit/test_sv01_track.py |
| FR-005 | llm/lm01_extraction.py, config/extraction.yaml | Built | post-processing in unit/test_llm_postprocessing.py |
| FR-006 | lm01 page and quote, quote verified on page | Tested | unit/test_llm_postprocessing.py |
| FR-007 | lm01 unverifiable or unstated -> not found | Tested | unit/test_llm_postprocessing.py |
| FR-008 to FR-011 | services/sv02_consistency.py | Tested | unit/test_sv02_consistency.py |
| FR-012 to FR-015 | agents/ag02_land_rights.py validators | Tested (scripted model) | agents/test_framework_and_ag02.py |
| FR-016 | workflow/gates.py | Tested | workflow/test_golden_scenario.py, api/test_api.py |
| FR-017 | sv03 `screening_capacity` (BR-002) | Tested | unit/test_sv03_screens.py |
| FR-018 to FR-020 | services/sv03_screens.py | Tested | unit/test_sv03_screens.py |
| FR-021 | orchestrator `run_study_path` | Tested | workflow/test_golden_scenario.py |
| FR-022, FR-023 | ag01 output schema, generic evidence validator | Built | |
| FR-024 | ag01 validator | Tested (scripted model) | agents/test_ag01_study_path.py |
| FR-025 | ag01 decided in code before the model | Tested | agents/test_ag01_study_path.py |
| FR-026 | sv03 `_export_limit_to_pass` | Tested | unit/test_sv03_screens.py (see OQ-08) |
| FR-027 | gates and letter_facts.py | Tested | workflow/test_golden_scenario.py |
| FR-028 | lm02 placeholders, `validate_template` | Tested | unit/test_llm_postprocessing.py |
| FR-029, FR-030 | sv05 `edit_letter`, `issue_letter` | Tested | unit/test_sv05_case_record.py |
| FR-031 | gates `check_approval_letter_allowed` | Tested | workflow/test_golden_scenario.py |
| FR-032 | ag03 validator; comparison tool | Tested | agents/test_ag03_cure_verification.py |
| FR-033, FR-034 | ag03 schema; new issues become deficiencies with their own window | Built | window rule tested in unit/test_sv04_clocks.py |
| FR-035, FR-036 | sv03 `mark_changes`, orchestrator phase B | Tested | unit and workflow tests |
| FR-037 to FR-041 | services/sv04_clocks.py | Tested | unit/test_sv04_clocks.py |
| FR-042 | gates at A6, A8, A12, B5, B7 via letters and screening | Partial | no gate yet stops moving on without A12 outside letters |
| FR-043 to FR-045 | sv05 `override`, `Finding.effective_payload` | Tested | unit/test_sv05_case_record.py |

## Non-functional requirements

| ID | Where | Status |
| --- | --- | --- |
| NFR-001 | deterministic services, fixed rounding, deterministic IDs | Tested (three runs) |
| NFR-002 | llm/pinning.py, replay mode | Tested for agents; LLM-01/02 built |
| NFR-003 | SourceRef on every value | Built; the UI must render the links |
| NFR-004 | agents/framework.py RetrievalRecorder | Tested |
| NFR-005 | ValueOrigin on every value | Built; the UI must style it |
| NFR-006 | settings `ENERGIZE_DISABLED_CAPABILITIES`, ABSENT findings | Tested |
| NFR-007 | failed agents and model calls leave ABSENT findings; letter template fallback | Tested |
| NFR-008 | repository/case_store.py `reset_case` | Tested; seed export tooling Not yet |
| NFR-009 | async jobs for agents (WBS 5.6) | Not yet |
| NFR-010 | config/*.yaml, strict loading | Tested |
| NFR-011 | no outbound sending code exists; network policy is Infra's | Data / Infra |
| NFR-012 | sv05 audit and decisions | Tested |

## Business rules

| ID | Where | Status |
| --- | --- | --- |
| BR-001 | sv01 inclusive limit | Tested (exactly 5.0 MW) |
| BR-002 | sv03 `screening_capacity` | Tested |
| BR-003 | sv02 tolerance, inclusive | Tested (exactly at tolerance) |
| BR-004 | route list must include corner touches | Data |
| BR-005, BR-006 | sv03 ratio screens, inclusive | Tested (exactly at limit) |
| BR-007 | sv03 `aggregate_generation` | Tested (suspended counts, withdrawn does not) |
| BR-008 | ag01 `check_study_applicability` | Tested (S-07 not applicable) |
| BR-009 | ag01 `check_upgrade_timing` | Tested (CP-55 late) |
| BR-010 to BR-014 | services/sv04_clocks.py | Tested |
| BR-015 | sv05 frozen letters, fingerprint check | Tested |
| BR-016 | gates, override lifts | Tested |

## Acceptance criteria (BRD 15)

| Area | Covered by |
| --- | --- |
| Queue screen | `queue_overview`; workflow/test_golden_scenario.py |
| Application review, three deficiencies with citations | unit/test_sv02_consistency.py |
| Land rights chain with conflicting and unresolved | agents/test_framework_and_ag02.py (scripted) |
| Screening 8.5 MW against 3.3 MW | unit/test_sv03_screens.py |
| Study path with both qualifications | validator enforces both (agents/test_ag01_study_path.py); live run Not yet |
| Correspondence values match the record | placeholders filled from the case record |
| Approval gate | workflow and API tests |
| Override visible with original | unit/test_sv05_case_record.py |
| Resubmission cured, partly cured, not cured | workflow/test_golden_scenario.py (engineer-completed) |
| Identical repeat runs | workflow/test_golden_scenario.py |
| Phase B standalone from pre-loaded state | workflow/test_golden_scenario.py |
| Each agent can be disabled | agents and workflow tests |
