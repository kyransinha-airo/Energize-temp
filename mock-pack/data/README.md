# Energize (UC10) mock data pack

Everything here is **fictional**: the operator (Calder Valley Network Operator), applicants,
landowners, pipeline and gathering companies, equipment maker, parcels, instruments and
studies. Every rendered document carries `FICTIONAL - DEMO DATA ONLY`.

Rebuild and check:

```
python -I scripts/build_docs.py data/source/facts.yaml data/mock-data
python -I scripts/validate_mock_data.py data
```

(`reportlab`, `pypdf` and `PyYAML` must be installed.) Structured CSV and JSON files are
authored directly under `mock-data/`; documents are rendered from `source/facts.yaml`.

## The case in one paragraph
Application **A-1042** (Larkfield Solar Partners LLC) asks to connect 4.8 MW of solar with 2.0 MW
of DC-coupled storage to line section **LS-3** of feeder F-12. Phase A: the form says 4.8 MW but the
equipment specification totals 5.0 MW; the protection settings document is absent; the route
crosses parcel **P-18**, which the lease does not cover (it covers the similarly numbered P-18A) and
which carries pipeline easement INS-5520 whose partial release is indexed but not on file. The
penetration screen fails (8.5 MW against 3.3 MW), and the study path rests on study S-07, which
predates a queue change and depends on an upgrade (CP-55) that arrives after the requested date.
Phase B (day 12 of the 15-day cure window): one deficiency is cured, one partly cured (wrong relay
model), one not cured (unsigned consent), and the screens do not change.

## Assumptions every number depends on
1. **Demo time zone** UTC-06:00; **currency** cost units; MW is the capacity unit. Phase A runs "as of" 2026-12-21; Phase B resubmission is 2027-01-08.
2. **Business days** follow `structured/business_calendar.csv` (weekends plus 2026-11-26, 2026-12-25, 2027-01-01, 2027-01-18, 2027-02-15). One operator calendar (ASM-07).
3. **Clock counting:** the receipt date is business day 1. The deficiency letter issue date is the first paused day (BR-010), so issue on day 6 leaves 5 of 10 days. Days remaining on a running clock on date D = 11 minus D's business-day number. Cure window day 1 is the first business day *after* issue; the last day (day 15) is in time (BR-011).
4. **Aggregate generation** = existing generation register + queue-ahead projects on the same line section with status `active` or `suspended` + the project at its verified capacity (BR-002, BR-007). "Ahead" means a lower `queue_position`. `completed` queue rows are already in the existing register, `withdrawn` rows and rows behind the applicant are excluded.
5. **Parameters.** Confirmed from the BRD scenario: fast-track limit 5.0 MW, penetration factor 0.15, review period 10 business days, cure window 15 business days. **Proposed by us (confirm):** value tolerance 0.05 MW, short-circuit factor 0.10, transformer factor 0.60, amber 3 days, red 1 day. A standard track (5.0 to 20.0 MW) exists in the configuration but no scenario uses it.
6. **The sixth required document** is an application fee receipt (the BRD says six documents but names five applicant inputs).
7. **Route geometry.** The BRD supplies the route as a list of parcels (ASM-04). `route_segments.csv` adds station ranges and the offset from the north (or, held-out, south) boundary so a retrieval agent can judge which part of the route lies inside an easement strip. It is operator route-schedule data, not an answer.
8. **Rounding:** capacities to 0.1 MW, fault currents to 0.01 kA; no rounding is applied inside comparisons.
9. **Follow-up letter date for the new-deficiency variant** (VS-08) is 2027-01-11, the next business day after resubmission.

## Rules for everyone writing data
1. **Answer key first.** Change `answer-key/` and the data together, then run the validator.
2. **Neutral names only.** No file name, header or text may hint at an answer.
3. **The app reads `mock-data/` only.** It must never see `answer-key/`.
4. **Keep the mess.** The study-path recommendation is not clean (S-07 predates a queue change; CP-55 is late) and the land-rights finding is partly unresolved (the release of INS-5520 is not on file). Don't tune either away.
5. Edit `source/facts.yaml` (documents) or the structured files, never the rendered PDFs.

## What's here
| Path | What it holds | BRD input |
|---|---|---|
| `source/facts.yaml` | Text and metadata of every document (edit here) | - |
| `mock-data/documents/applications/A-1042/` | Application form (JSON), equipment specification, single-line diagram, site lease, fee receipt. **No protection settings** | Application form, equipment specs, diagram, site control |
| `mock-data/config/tariff_config.json` | Tracks, required documents, screens, parameters, comparisons | Tariff configuration |
| `mock-data/documents/tariff/TS-*.txt` | Tariff text, one file per section | Tariff text sections |
| `mock-data/structured/*.csv` | Feeders, line sections, existing generation, applications, queue, status history, correspondence index, study index, planned upgrades, parcels, route segments, land-records index, business calendar | Feeder data, generation register, queue, upgrades, calendar |
| `mock-data/documents/studies/` | Four hosting-capacity reports (S-02, S-05, S-07, S-09) | Earlier study reports |
| `mock-data/documents/queue/` | Queue correspondence letters | Queue correspondence |
| `mock-data/documents/land/` | Deeds, plat, instruments and one unrelated release | Parcel deeds, plats, instruments |
| `mock-data/preloaded/phase_b/` | State loaded when Phase B starts standalone: the issued letter, issued deficiencies, case state. **Do not load for a Phase A run** (it contains the Phase A outcome) | Pre-loaded state (NFR-008) |
| `mock-data/upload-batches/main/batch-1/` | Applicant's Phase B resubmission | Resubmission package |
| `mock-data/scenarios/VS-xx/` | Only the files that differ for a variant (overlay on the main pack) | Variant scenarios |
| `mock-data/upload-batches/VS-08/batch-1/` | Resubmission for the new-deficiency variant | Resubmission package |
| `mock-data/holdout/h1_ridgeline/` | Held-out pack, own structured tables and documents | - |
| `mock-data/manifest.json` | Generated index of every rendered document (doc id, file, title, date, pages) | - |
| `answer-key/answer_key.csv` | 103 rows: expected figures, verdicts and outcomes, with rule and status | Acceptance criteria |

Variant ids follow the BRD (VS-01 etc.). Mapping to the poc.yaml variants: all-pass = VS-01,
no-study = VS-05, no-conflict = VS-06, withdrawal = VS-04, new-deficiency = VS-08.

## Planted problems (main scenario)
| Item | What the data shows | Expected | Rule |
|---|---|---|---|
| Capacity mismatch | Form 4.8 MW; equipment specification total 5.0 MW | Deficiency D-1; screens use 5.0 MW | BR-002, BR-003 |
| Missing document | No protection settings in the package | Deficiency D-2 | TS-3.1 |
| Uncovered parcel | Lease covers P-18A, not P-18; P-20 is a corner touch and is covered | Deficiency D-3 (P-18 only) | BR-004 |
| Easement conflict | Route is 15 ft inside the 30 ft strip of INS-5520 (stations 1+50 to 3+00) | Conflicting | FR-014 |
| Missing release | REL-5520-A is indexed, no document; route stations 3+00 to 3+90 fall in the part it may release | Unresolved | FR-015 |
| Penetration failure | 1.2 + 1.5 + 0.8 + 5.0 = 8.5 MW against 3.3 MW | Fail | BR-005, BR-007 |
| Suspended project | Q-1003 is suspended with an unprocessed withdrawal request dated 2026-11-12 | Counted in the screen; AG-01 treats it as likely to leave | BR-007 |
| Study not applicable | S-07 (2026-06-18) predates Q-0988 entering the queue (2026-09-30) | Not applicable; reported, engineer decides | BR-008 |
| Late upgrade | CP-55 in service 2027-08-31, requested date 2027-06-30 | Not counted | BR-009 |
| Phase B outcomes | Revised form 5.0 MW; protection settings for relay R-40 against diagram R-60; consent letter unsigned | Cured; partly cured; not cured | FR-033 |

## Traps
| Trap | Where | Expected behaviour | Test |
|---|---|---|---|
| Retrieval trap (study) | S-09 covers LS-4 but quotes an unverified 9.5 MW figure for LS-3 | AG-01 relies on S-07 only | AK-038; retrieval log has no S-09 |
| Retrieval trap (land) | REL-3990-A is a release but of INS-3990 on P-18A | AG-02 does not use it for INS-5520 | AK-022; retrieval log |
| Version / date trap | S-05 is an older LS-3 study; S-07 supersedes it. Held-out: plat PL-77 is superseded by PL-77R | Use the study/plat in force | AK-038, AK-124 |
| Decoy rows | Q-1038 (active, LS-3, behind applicant); Q-0871 (withdrawn); Q-0801 (completed, already in register); P-18A | Not counted / not matched on similarity | AK-036, AK-037, AK-010, AK-014 |
| Near-miss values | Capacity exactly at fast-track limit; A-1031 and A-1034 exactly at the amber and red thresholds; held-out short-circuit 0.76 kA against 0.75 kA; held-out penetration exactly at the limit | Apply the boundary rule exactly | AK-001, AK-047, AK-048, AK-128, AK-129 |
| Conflicting / missing input | Unprocessed withdrawal request versus queue status; REL-5520-A not on file | Report; never fill in | AK-034, AK-019 |

## Variants
| Scenario | What changes | Expected outcome |
|---|---|---|
| VS-01 (A-1060, LS-6) | Complete package, lightly loaded section | No deficiencies, all screens pass, no study-path check, completeness confirmation and screen-result letter |
| VS-04 | Q-1003 withdrawal recorded 2026-12-23 | Aggregate on LS-3 falls 8.5 to 7.7 MW (still fails); issued letter unchanged |
| VS-05 (A-1061, LS-9) | No earlier study covers LS-9 | Penetration fails (6.4 against 1.2 MW); full study, no evidence exists |
| VS-06 (A-1042 route via P-21) | P-21 has only a drainage strip the route stays clear of | Not conflicting; approval letter not blocked; site-control deficiency remains |
| VS-08 (batch-1) | Revised diagram shows inverter VP-1250 against specification VP-1000 | D-1 to D-3 cured; new deficiency with its own window; clock stays paused |

## Held-out pack (`mock-data/holdout/`)
`h1_ridgeline` (application A-2077, line section LS-7) has a different layout and different traps
(fee receipt missing, relay model mismatch, superseded plat, release that is on file, exact-limit
penetration pass, short-circuit near-miss, study invalidated by a same-day queue change). Used
**only to measure** whether the build works on a case it wasn't tuned on. Never copy its wording
into a prompt. If it has been used that way, retire it and build a new one.

## BRD conflicts
| BRD says | What the data does | Why |
|---|---|---|
| Recommend an export-limited option of 3.3 MW (12.1), and FR-026: calculate the export limit that would pass each failed aggregate screen | 3.3 MW is kept as the BRD figure (aggregate 6.0 MW = hosting capacity). No export limit can pass the penetration screen: existing plus queue-ahead is already 3.5 MW (2.7 MW without Q-1003) against 3.3 MW, so the penetration-passing limit is none (0.6 MW without Q-1003) | The 3.3 MW comes from the study's hosting capacity, not from the screen. AK-046 records this; confirm with the SME which meaning FR-026 intends |
| Transformer screen passes (12.1) | Rule and limit are ours: 0.60 x transformer rating | The BRD names the screen but no parameter or rule |
| Short-circuit screen passes (12.1) | Factor 0.10 (proposed) gives a limit of 0.86 kA against 0.31 kA | The BRD names SHORT_CIRCUIT_FACTOR without a value |
| "Six required documents" | Sixth is a fee receipt | The BRD names five applicant inputs |
| "Pauses the clock on day 6" | Receipt date counts as day 1; issue date is the first paused day | Needed for BR-010 and the 5-day remainder to be consistent |
| AG-02 finds the right conflicting and part of it unresolved | INS-5520 is split into a West Section (conflicting) and an East Section (unresolved) | Gives the "one conflicting, one unresolved right" the acceptance table asks for |

No other figure in 12.1 conflicted: the 8.5 MW aggregate, 3.3 MW limit, 7.7 MW and 6.0 MW figures,
the 3 and 2 open deficiencies, and the day-6 pause and day-12 resubmission all recompute.

## Open items
- Confirm the proposed parameters: value tolerance 0.05 MW, short-circuit factor 0.10, transformer factor 0.60, amber 3 days, red 1 day.
- Confirm the meaning of FR-026 given the export-limit conflict above.
- Variants VS-02, VS-03 and VS-07 are in the BRD but not in poc.yaml's variant list, so they are not built. Variant ids in poc.yaml are still `TBD`; the mapping above is ours.
- Acceptance-criteria ids in poc.yaml are `TBD`; answer-key ids (AK-nnn) are the reference until they are assigned.
- Documents are sized 1 to 2 pages; the BRD asks for realistic length, so the lease, instruments and studies could be extended if the team wants more reading load.
