# Golden-scenario test fixture (tests only)

Minimal data pack for the BRD 12.1 scenario (application A-1042), used by the automated tests.
It is NOT the demo mock data pack, which is produced separately (see docs/DATA_CONTRACT.md).
It also serves as a small worked example of that contract.

Figures stated in the BRD are used as given: 4.8 MW form / 5 x 1.0 MW inverters, 2.0 MW storage,
LS-3 on F-12 with 22.0 MW peak load, 1.2 MW existing generation, Q-0988 1.5 MW active,
Q-1003 0.8 MW suspended, study S-07 (6.0 MW hosting capacity after CP-55), parcel P-18,
plat PL-331, pipeline easement INS-5520, relay models R-40 / R-60.

Everything else is invented for the tests: dates, record IDs other than the above (DEED-P18,
REL-5520-A, G-201 ...), available fault current, document wording and tariff section text.
Documents are .txt files with pages separated by form-feed characters.
