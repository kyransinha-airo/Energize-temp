# Mock data contract (proposal, to reconcile with the mock data generator)

This is the layout `repository/local.py` reads. It was written before the mock data pack exists,
so treat it as a proposal (OQ-14). If the generated pack differs, change the adapter rather than
the services: every service, tool and test depends only on the protocols in
`repository/base.py`. A small worked example of the whole contract lives in
`tests/fixtures/golden/`.

All data is fictional (BRD section 11, constraint in section 14). PDFs must be text-based, not
scans (ASM-08). For quick iteration a `.txt` file is accepted wherever a PDF is, with pages
separated by form-feed characters.

## Folder layout

```
data/
  applications/<APPLICATION_ID>/
    phase_a/application.json         application form (schema below)
    phase_a/documents/<files>        attachments named in application.json
    phase_b/resubmission.json        response package (schema below)
    phase_b/documents/<files>        new or replaced documents only
  network/line_sections.csv
  network/existing_generation.csv
  queue/queue.csv
  queue/status_history.csv
  queue/correspondence/index.csv     plus the letter files it names
  studies/index.csv                  plus 3-4 study reports (AG-01 needs them)
  upgrades/planned_upgrades.csv
  land/parcels.csv
  land/index.csv                     plus deeds, plats, instruments, releases, consents
  tariff/clauses/<SECTION_ID>.txt    one file per tariff section (AG-03 needs them)
  calendar/business_days.csv         optional; Mon-Fri is used if absent
  seed/<APPLICATION_ID>/phase_a.json pre-loaded case state for reset (NFR-008), exported
  seed/<APPLICATION_ID>/phase_b.json from a reviewed run, not hand-written
```

File paths inside index files are relative to the folder holding the index.

## application.json

| Field | Type | Notes |
| --- | --- | --- |
| application_id | string | e.g. A-1042 |
| received_date | date (YYYY-MM-DD) | starts the review clock (FR-037) |
| applicant_name | string | |
| technology | solar, storage, solar_plus_storage | |
| generation_capacity_mw | number | the "form capacity" (OQ-15) |
| storage_capacity_mw | number or null | |
| export_mode | full, limited, none | |
| export_limit_mw | number or null | |
| requested_in_service_date | date | used by BR-009 |
| feeder_id, line_section_id | string | |
| route_parcels | list of parcel IDs | every parcel crossed, including corner touches (BR-004, ASM-04) |
| route_description | string or null | where the route runs within parcels; AG-02 needs it (OQ-13) |
| attachments | list of {doc_id, document_type, file} | document_type keys are in config/tariff.yaml |

The schema is strict: unknown fields are rejected, so drift shows up immediately.

## resubmission.json

`application_id`, `received_date`, `responds_to_letter_id` (the issued letter, e.g.
`LTR-A-1042-01`), `revised_form` (a full application form), `attachments` (new or replaced
documents only), `cover_note`.

## CSV files

| File | Columns |
| --- | --- |
| network/line_sections.csv | line_section_id, feeder_id, peak_load_mw, available_fault_current_ka, transformer_rating_mva |
| network/existing_generation.csv | generator_id, line_section_id, capacity_mw, technology |
| queue/queue.csv | queue_id, application_id, line_section_id, queue_position, capacity_mw, technology, entered_queue_date, current_status |
| queue/status_history.csv | queue_id, effective_date, status, note |
| queue/correspondence/index.csv | doc_id, queue_id, date, kind, file |
| studies/index.csv | study_id, line_section_id, study_date, title, file |
| upgrades/planned_upgrades.csv | upgrade_id, line_section_id, description, planned_in_service_date, status |
| land/parcels.csv | parcel_id, owner, deed_id |
| land/index.csv | record_id, record_type, parcel_id, references, releases_record_id, recorded_date, file |
| calendar/business_days.csv | date, is_business_day (true/false) |

Conventions that the logic depends on:

- The application under review appears in `queue.csv` with its `application_id` filled in.
  Queue-ahead projects are those on the same line section with a lower `queue_position`.
- Queue status values: `entered`, `active`, `suspended`, `withdrawn`. Statuses counted in
  aggregate screens are configured (`queue.counted_statuses`; BR-007 counts active and
  suspended). A withdrawal request that the queue has not processed exists only as
  correspondence, with no `withdrawn` status row (the Q-1003 case in BRD 12.1).
- `status_history.csv` is what BR-008 checks: any queue-ahead entry or status change on or after
  a study's date makes that study not applicable.
- `land/index.csv`: `references` is a semicolon-separated list of record IDs (deed -> plat ->
  instruments). A release names the instrument it releases in `releases_record_id`. A record
  that the index references but that is not in the records (the missing partial release in BRD
  12.1) is a row with an empty `file`; retrieval then reports not found and AG-02 must classify
  the right as unresolved (FR-015). AG-02 needs a chain of at least three linked instruments.
- Study reports must name the line section they cover (ASM-02) and state their conclusions, such
  as hosting capacity, in text that AG-01 can read.

## Extraction fields the documents must state

`config/extraction.yaml` lists the values LLM-01 requests per document type. A value that a
document does not state becomes a "value not found" deficiency (FR-009). For the golden scenario
to produce exactly the three phase A deficiencies, the mock documents must state every configured
field except where a deficiency is intended:

| Document type | Fields |
| --- | --- |
| equipment_spec | inverter_model, inverter_count, inverter_unit_rating_mw (total is calculated in code) |
| single_line_diagram | relay_model, inverter_model |
| protection_settings | relay_model |
| site_control | instrument_type, parcels_covered |

## Golden scenario facts (BRD 12.1) the pack should reproduce

Form 4.8 MW; equipment 5 x 1.0 MW; storage 2.0 MW; LS-3 on F-12; peak load 22.0 MW; existing
generation 1.2 MW; Q-0988 1.5 MW active and entered after study S-07; Q-1003 0.8 MW suspended with
an unprocessed withdrawal request dated the month before review; S-07 states 6.0 MW hosting
capacity after upgrade CP-55; CP-55 in service two months after the requested in-service date;
route crosses P-18 outside the lease; deed -> plat PL-331 -> pipeline easement INS-5520 along the
north boundary; a partial release of INS-5520 listed in the index but missing from the records;
protection settings missing in phase A; phase B protection settings for relay R-40 while the
diagram shows R-60; phase B pipeline consent letter unsigned; resubmission on day 12 of the cure
window.
