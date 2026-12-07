# Mapping: mock pack -> `docs/DATA_CONTRACT.md` (Energize-temp)

For whoever updates `repository/local.py` (OQ-14). The pack is the source of truth for names and
values (the answer key refers to them); the services and protocols in `repository/base.py` stay
as they are. Paths below are relative to `data/mock-data/`.

Checked against `domain/application.py`, `domain/network.py`, `domain/land.py` and `local.py`
on the repo's default branch. Models use strict validation, so every difference below is a
failure, not a warning, until the adapter maps it.

## 1. Layout

| Contract | Pack |
| --- | --- |
| `applications/A-1042/phase_a/application.json` | `documents/applications/A-1042/application_form.json` |
| `applications/A-1042/phase_a/documents/*` | `documents/applications/A-1042/*.pdf` |
| `applications/A-1042/phase_b/resubmission.json` | `upload-batches/<scenario>/batch-1/application_form.json` (revised form) + `RESP-*.pdf` (cover note) |
| `applications/A-1042/phase_b/documents/*` | `upload-batches/<scenario>/batch-1/*.pdf` |
| `network/line_sections.csv` | `structured/line_sections.csv` + `structured/feeders.csv` |
| `network/existing_generation.csv` | `structured/existing_generation.csv` |
| `queue/queue.csv` | `structured/queue.csv` |
| `queue/status_history.csv` | `structured/queue_status_history.csv` |
| `queue/correspondence/index.csv` | `structured/queue_correspondence.csv`; files in `documents/queue/` |
| `studies/index.csv` | `structured/study_reports.csv`; files in `documents/studies/` |
| `upgrades/planned_upgrades.csv` | `structured/planned_upgrades.csv` |
| `land/parcels.csv` | `structured/parcels.csv` |
| `land/index.csv` | `structured/land_records_index.csv`; files in `documents/land/` |
| `tariff/clauses/<id>.txt` | `documents/tariff/<id>.txt` |
| `calendar/business_days.csv` | `structured/business_calendar.csv` |
| `seed/A-1042/phase_*.json` | `preloaded/phase_b/*` (hand-built; replace with an exported run when one exists) |

Not in the contract: `config/tariff_config.json`, `structured/route_segments.csv`, the scenario
folders (`scenarios/VS-*`), and `holdout/h1_ridgeline`.

## 2. Application form (`ApplicationForm`)

The pack form is nested; the model is flat and rejects unknown fields.

| Model field | Pack source |
| --- | --- |
| `application_id` | `application_id` |
| `received_date` | `submitted_on` (Phase A: 2026-12-11; the review clock starts on the receipt date in `structured/applications.csv`, `received_at`; use that for the clock) |
| `applicant_name` | `applicant.name` |
| `technology` | `project.technology`; value `solar_with_storage` -> `solar_plus_storage` |
| `generation_capacity_mw` | `project.capacity_mw` (4.8 on the form) |
| `storage_capacity_mw` | `project.storage_power_mw` |
| `export_mode`, `export_limit_mw` | **absent in the pack.** Default `full` / `null` for the main scenario; the limited-export option is derived by AG-01, not stated on the form |
| `requested_in_service_date` | `project.requested_in_service_date` |
| `feeder_id`, `line_section_id` | `project.feeder_id`, `project.line_section_id` |
| `route_parcels` | `route.parcels_crossed` |
| `route_description` | **absent.** Build from `structured/route_segments.csv` (segment, station range, offset from the north boundary in ft), or agree a text field (OQ-13) |
| `attachments[]` | file names only in the pack. `doc_id` = file stem, `document_type` by prefix: `EQ` equipment_spec, `SLD` single_line_diagram, `PS` protection_settings, `SC` site_control, `FEE` fee_receipt |

`project.protection_relay_model` (R-60) is extra; the contract does not use it.

## 3. CSV columns

| File | Contract column | Pack column |
| --- | --- | --- |
| line_sections | `transformer_rating_mva` | in `feeders.csv`, join on `feeder_id` |
| existing_generation | `generator_id` | `generation_id` (extras: `name`, `in_service_date`, `queue_id`) |
| queue | `entered_queue_date` | `entered_queue_at` (ISO timestamp with offset; take the date part) |
| queue | `current_status` | `status` |
| queue | `technology` | **absent** (no queue-ahead logic needs it; default to empty or look it up from the application) |
| queue_status_history | `effective_date`, `status`, `note` | `effective_at` (timestamp), `to_status`, `source` (extra: `history_id`, `from_status`) |
| queue_correspondence | `doc_id`, `date`, `kind`, `file` | `correspondence_id`, `document_date`, `subject` / `direction`, `file` (path is already relative to `mock-data/`) |
| study_reports | `study_date` | `report_date` (extras: `hosting_capacity_mw`, `assumed_upgrade_id`; the model must not rely on them, AG-01 reads the PDF) |
| planned_upgrades | `planned_in_service_date` | `in_service_date` |
| parcels | `owner`, `deed_id` | `owner_name`; no `deed_id` (use the land index: the deed record for the parcel) |
| land_records_index | `references` | `refers_to` (semicolon-separated) |
| land_records_index | `recorded_date` | `recorded_on` |
| land_records_index | `releases_record_id` | **absent.** A release's `refers_to` holds the instrument it releases |
| land_records_index | `record_type` = `instrument` | `easement` (map to `instrument`) |
| business_calendar | `is_business_day` | same; values `Y`/`N` (the adapter already accepts `y`); extra `note` column |

File columns: the pack's `file` is relative to `mock-data/`; the contract's is relative to the
index's folder. An empty `file` means the document is missing (`REL-5520-A`), as the contract says.

## 4. Vocabulary and values

- **Queue status.** The pack adds `completed` (Q-0801, finished before the case). Closed set in
  the pack: `active`, `suspended`, `withdrawn`, `completed`. The contract's `entered` is not used.
  Counted in aggregates: `active` and `suspended`. A processed withdrawal and a completed
  project are excluded.
- **Unprocessed withdrawal (Q-1003).** Queue status stays `suspended`; the withdrawal request
  exists only as `CORR-1003-B` (2026-11-12). No `withdrawn` history row, as the contract
  requires.
- **Applicant in queue.** A-1042 is Q-1042 at position 19 on LS-3. Queue-ahead = same line
  section, lower position, counted status. Q-1038 (position 21, entered after A-1042) is
  deliberately not ahead.
- **Timestamps.** Pack tables carry ISO 8601 with offset (-06:00); the models take dates.

## 5. Settings that must agree (answer key depends on them)

| Setting | Pack | Contract / config today |
| --- | --- | --- |
| Receipt date counts as business day 1 | yes | `clock.count_receipt_day: false` -> set `true` (OQ-06) |
| Value tolerance | 0.05 MW, absolute | same |
| Short-circuit factor | 0.10 | same |
| Amber / red | 3 / 1 days | same |
| Transformer screen | factor 0.60 of the feeder's transformer rating, in `tariff_config.json` | disabled (OQ-03). Enable with 0.60 for the pack's answer-key rows to reproduce |
| Required documents | six, adds `fee_receipt` | five (OQ-02) |
| Project fault contribution | stated on the equipment spec: 0.31 kA | no source (OQ-05) |

All of these are proposals, not BRD facts. The answer key marks them `proposed`.

## 6. Extraction fields

Every field in `config/extraction.yaml` is stated in the Phase A documents, except the
protection settings document, which is absent from Phase A on purpose (the missing-document
deficiency). Phase B `PS-1042-R1.pdf` names relay R-40 while the diagram says R-60 (intended).
`site_control` states `Site lease agreement` as the instrument and lists P-18A where the route
crosses P-18 (intended).
