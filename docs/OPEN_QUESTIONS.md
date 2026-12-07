# Open questions and source-document conflicts

Found while building the skeleton from the BRD v1.0, the one-pager v1.0, the WBS and the As-Is and
To-Be process images. Each item says what the skeleton does today so the build is not blocked,
and where in the code that choice lives. Code and config refer to these by ID (OQ-xx).

## Conflicts between source documents

### OQ-01. To-Be diagram ordering contradicts the BRD

The To-Be image runs technical screening
(step 3) straight after document review and before the deficiency letter, and triggers the land
rights check from the user after screening (step 5). The BRD makes completeness the gate for
screening (FR-016, governing principle, "the most likely way to get this wrong is to run the
screens on the application form as soon as it arrives"), runs AG-02 automatically at A5 when SV-02
finds a parcel outside site control, and runs screening at A10 alongside the cure window. The
skeleton follows the BRD. The diagram should be corrected before it is shown to an SME audience.

### OQ-02. Six required documents, five named

BRD 12.1 says the fast track lists six required
documents; section 11 names five applicant document types (form, equipment specification,
single-line diagram, protection settings, site control). Config lists five. Possibly a separate
storage specification. Where: `config/tariff.yaml` tracks.FAST.required_documents.

## Missing definitions

### OQ-03. Transformer screen

Named in 12.1 ("short-circuit and transformer screens pass") but
has no business rule, formula or parameter. The screen is configured but disabled and reports
`not_evaluated`, never a pass. Needs: formula, parameter name and value, input source (line
section transformer rating is assumed in the data contract).

### OQ-04. Parameter values not given anywhere

SHORT_CIRCUIT_FACTOR (placeholder 0.10),
VALUE_TOLERANCE (placeholder 0.05 MW absolute; also whether it is absolute or relative),
AMBER_DAYS (3) and RED_DAYS (1), and the letter contact line. All are marked [PLACEHOLDER] in
`config/`. The scenario only constrains the tolerance to be below 0.2 MW.

### OQ-05. Project fault contribution

BR-006 compares the project's fault contribution with a
share of available fault current, but nothing says where the project's figure comes from (a value
on the equipment specification, a multiple of inverter rated current, or a feeder study value).
Until decided, the short-circuit screen is `not_evaluated` unless the engineer enters the value
(`POST /applications/{id}/screening` with `project_fault_contribution_ka`).

### OQ-06. Clock counting conventions

"Paused on day 6" depends on whether the receipt date is
business day 1. The skeleton treats the next business day as day 1 (`clock.count_receipt_day:
false`), the restart date as a running day, and issuing a completeness confirmation as the point
the clock stops (deemed complete). Where: `services/sv04_clocks.py`.

### OQ-07. Track assignment timing versus BR-002

FR-001 assigns the track from form values at A2,
before extraction. BR-002 says capacity for the track is the larger of form and verified values.
The skeleton re-runs SV-01 after SV-02 and records a new track finding with a warning if the
verified capacity changes the track. In the golden scenario it does not (5.0 MW is exactly at the
limit, BR-001).

### OQ-08. FR-026 export limit versus the scenario's 3.3 MW option

Under FR-026 the export
limit that passes the penetration screen is limit minus other generation: 3.3 - (1.2 + 1.5 + 0.8)
= -0.2 MW, so no export limit passes. The 3.3 MW export option in 12.1 comes from AG-01's study
evidence (S-07 hosting capacity 6.0 MW minus 1.2 and 1.5 MW, with Q-1003 assumed gone). That it
equals the 3.3 MW penetration limit is a coincidence of the figures. The demo script should
present the derivation correctly; the skeleton reports "no export limit passes (-0.2 MW)" from
SV-03 and leaves the 3.3 MW figure to AG-01's calculation tool.

### OQ-09. "Approval letter" is not one of the defined letters

FR-031, BR-016 and OBJ-05 block an
"approval letter", but section 10 defines deficiency, follow-up, completeness confirmation and
screen-result letters. Config treats completeness confirmation and screen-result as approval
letters. Also open: whether completing an absent land-rights finding by hand counts as the
"override with reason" that lifts the BR-016 block (the skeleton treats any override as lifting
it), and what "next step and its period" in the completeness confirmation should say.

### OQ-10. Alert tier while the review clock is paused

FR-040 asks for days remaining and an alert
tier per open application. While paused, the review clock is not at risk but the cure window is.
The skeleton bases the tier on the nearest open cure window while paused, and on the review clock
while running, and reports which basis it used.

### OQ-11. Deemed withdrawal with per-item cure windows

BR-013 gives a new deficiency its own
window. The skeleton flags deemed-withdrawal review (FR-041) when any open item's window has
expired. Confirm whether it should instead wait for the last window.

### OQ-13. Route geometry for AG-02

ASM-04 supplies the route as a list of parcels, but judging
"the route runs inside the easement strip" needs to know where the route runs within the parcel.
The data contract adds an optional `route_description` to the application form.

### OQ-15. Capacity for solar plus storage

The scenario compares 4.8 MW solar on the form with
5 x 1.0 MW inverters and ignores the 2.0 MW storage for track and screens. Confirm that track and
screening capacity is the generation capacity only, and how storage export is treated.

## Decisions for the team

### OQ-12. Model provider

The WBS puts the model endpoint on Azure (9.7) without naming the
service. The client uses langchain's `init_chat_model` with provider and model from environment
variables, so `azure_openai` (langchain-openai) or `azure_ai` (langchain-azure-ai) can be chosen
without code changes. Timeout and retry settings must be added once the integration is chosen,
because their parameter names differ by integration.

### OQ-14. Mock data format

`docs/DATA_CONTRACT.md` is a proposal written before the mock data
exists. Please reconcile it with the teammate generating the data. Only
`repository/local.py` needs to change if the format differs. Points that matter most: the
applicant must appear in the queue file (to work out queue-ahead projects), queue status
vocabulary (`active`, `suspended`, `withdrawn`, `entered`), every configured extraction field must
be stated in the mock documents unless a deficiency is intended, and a missing land record is an
index row with an empty `file` column.

## Minor

### OQ-16. BRD section numbering

The BRD jumps from section 15 (acceptance criteria) to 17 (glossary). Check whether a
section was dropped.
