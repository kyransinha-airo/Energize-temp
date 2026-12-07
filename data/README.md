# Mock data drop folder

Put the mock data pack here (or point `ENERGIZE_DATA_DIR` elsewhere). The expected layout and
columns are in `docs/DATA_CONTRACT.md`. Everything in this folder except this README is ignored
by git until the team decides whether mock data is versioned in the repo or deployed to Blob
Storage (WBS 2.2, 10.6).

To try the API before the pack is ready, use the small test fixture:
`ENERGIZE_DATA_DIR=tests/fixtures/golden`.
