# UC10 mock data pack

Fictional data for the A-1042 scenario, its variants and one held-out pack. Start with
`data/README.md` (assumptions, traps, BRD conflicts) and `data/CONTRACT_MAPPING.md` (how this
pack differs from `docs/DATA_CONTRACT.md`).

Rebuild and validate (needs reportlab, pypdf, PyYAML), from this folder:

    python -I scripts/build_docs.py data/source/facts.yaml data/mock-data
    python -I scripts/validate_mock_data.py data

`data/answer-key/` is for tests and evaluation only; the app must never read it.
`data/mock-data/holdout/` is for measurement only; do not use it to tune prompts.
