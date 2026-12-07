#!/usr/bin/env python3
"""Validate a mock pack against its answer key. Exits non-zero on any failure.

Usage:
    python -I scripts/validate_mock_data.py data

Expects:
    data/mock-data/            what the app reads (structured/*.csv, documents, manifest.json)
    data/answer-key/answer_key.csv
    data/source/facts.yaml     (optional) source of truth

Generic checks (keep them):
  1. The answer key sits outside mock-data/, and nothing in mock-data/ mentions "answer-key".
  2. Every quote in an answer-key `inputs` cell ("path: \"quote\"") appears verbatim, after
     whitespace normalisation, in the text extracted from that file.
  3. Every file named in `inputs` exists under mock-data/.
  4. Every rendered PDF carries the fiction marker.
  5. No banned answer-hinting word in file names, CSV headers or document ids.
  6. Answer-key ids are unique; status is confirmed / proposed.
  7. Foreign keys declared in FOREIGN_KEYS resolve.

POC-specific checks: add one pure function per computed figure in the FIGURES section and
register it with @figure("AK-xxx"). Each function reads the structured data and returns the
value; it must not import app code (it's an independent oracle). The validator compares it with
the answer key's `expected`.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

FICTION_MARK = "FICTIONAL - DEMO DATA ONLY"
BANNED = re.compile(
    r"decoy|trap|correct|wrong|expected|answer|fake|distractor|red_herring|gotcha|winner|must_find",
    re.IGNORECASE,
)

# ---------------------------------------------------------------- POC configuration
# (table, column) -> (table, column) it must exist in. Tables are CSV stems under structured/.
FOREIGN_KEYS: dict[tuple[str, str], tuple[str, str]] = {
    ("applications", "line_section_id"): ("line_sections", "line_section_id"),
    ("line_sections", "feeder_id"): ("feeders", "feeder_id"),
    ("existing_generation", "line_section_id"): ("line_sections", "line_section_id"),
    ("queue", "application_id"): ("applications", "application_id"),
    ("queue", "line_section_id"): ("line_sections", "line_section_id"),
    ("queue_status_history", "queue_id"): ("queue", "queue_id"),
    ("queue_correspondence", "queue_id"): ("queue", "queue_id"),
    ("study_reports", "line_section_id"): ("line_sections", "line_section_id"),
    ("planned_upgrades", "line_section_id"): ("line_sections", "line_section_id"),
    ("route_segments", "application_id"): ("applications", "application_id"),
    ("route_segments", "parcel_id"): ("parcels", "parcel_id"),
    ("land_records_index", "parcel_id"): ("parcels", "parcel_id"),
}

# ---------------------------------------------------------------- figures
FIGURES: dict[str, Callable[["Pack"], object]] = {}


def figure(ak_id: str):
    def wrap(fn: Callable[["Pack"], object]):
        FIGURES[ak_id] = fn
        return fn

    return wrap


# ---- independent oracle for the UC10 Energize pack (reads data only, never app code) ----
import datetime as dt
from decimal import Decimal as D

MAIN = "structured"
H1 = "holdout/h1_ridgeline/structured"
APP_DIR = "documents/applications"


def d_(x) -> D:
    return D(str(x))


def one(x: D) -> str:
    return str(x.quantize(D("0.1")))


def two(x: D) -> str:
    return str(x.quantize(D("0.01")))


def csvrows(p: "Pack", rel: str) -> list[dict[str, str]]:
    with (p.data / rel).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def table(p: "Pack", name: str, prefix: str = MAIN, scenario: str | None = None) -> list[dict[str, str]]:
    rows = csvrows(p, f"{prefix}/{name}.csv")
    if scenario and (p.data / f"scenarios/{scenario}/structured/{name}.csv").is_file():
        extra = csvrows(p, f"scenarios/{scenario}/structured/{name}.csv")
        key = list(rows[0].keys())[0]
        merged = {r[key]: r for r in rows}
        for r in extra:
            merged[r[key]] = r
        rows = list(merged.values())
    return rows


def prm(p: "Pack", key: str) -> D:
    cfg = json.loads((p.data / "config" / "tariff_config.json").read_text(encoding="utf-8"))
    return d_(cfg["parameters"][key])


def bdays(p: "Pack") -> list[dt.date]:
    return [dt.date.fromisoformat(r["date"]) for r in p.rows("business_calendar") if r["is_business_day"] == "Y"]


def day_number(p: "Pack", start: dt.date, d: dt.date) -> int:
    return sum(1 for x in bdays(p) if start <= x <= d)


def nth_bd(p: "Pack", start: dt.date, n: int) -> dt.date:
    return [x for x in bdays(p) if x >= start][n - 1]


def bd_after(p: "Pack", d: dt.date, n: int) -> dt.date:
    return [x for x in bdays(p) if x > d][n - 1]


def received(p: "Pack", app_id: str, prefix: str = MAIN, scenario: str | None = None) -> dt.date:
    r = next(r for r in table(p, "applications", prefix, scenario) if r["application_id"] == app_id)
    return dt.date.fromisoformat(r["received_at"][:10])


def tokens(text: str) -> list[str]:
    return re.findall(r"P-\d+[A-Z]?", text)


def station(s: str) -> int:
    a, b = s.split("+")
    return int(a) * 100 + int(b)


def form(p: "Pack", rel: str) -> dict:
    return json.loads((p.data / rel).read_text(encoding="utf-8"))


def spec_capacity(p: "Pack", rel: str) -> D:
    m = re.search(r"(?:total AC capacity of|Combined inverter output \(AC\):) ([0-9.]+) MW", p.text(rel))
    return d_(m.group(1))


def spec_fault(p: "Pack", rel: str) -> D:
    m = re.search(r"(?:point of connection is|point of connection:) ([0-9.]+) kA", p.text(rel))
    return d_(m.group(1))


def model_of(p: "Pack", rel: str, pat: str) -> str:
    return re.search(pat, p.text(rel)).group(1)


def route_parcels(p: "Pack", app_id: str, prefix: str = MAIN, scenario: str | None = None) -> list[str]:
    out: list[str] = []
    for r in table(p, "route_segments", prefix, scenario):
        if r["application_id"] == app_id and r["parcel_id"] not in out:
            out.append(r["parcel_id"])
    return out


def required_types(p: "Pack") -> list[str]:
    cfg = json.loads((p.data / "config" / "tariff_config.json").read_text(encoding="utf-8"))
    return next(t for t in cfg["tracks"] if t["track_id"] == "fast_track")["required_documents"]


def present_types(p: "Pack", folder: str) -> set[str]:
    cfg = json.loads((p.data / "config" / "tariff_config.json").read_text(encoding="utf-8"))["document_types"]
    out = set()
    for f in sorted((p.data / folder).iterdir()):
        for t, spec in cfg.items():
            if f.name == spec.get("file_pattern") or (spec.get("file_prefix") and f.name.startswith(spec["file_prefix"])):
                out.add(t)
    return out


def track(cap: D, p: "Pack") -> str:
    return "fast_track" if cap <= prm(p, "FAST_TRACK_LIMIT_MW") else "standard_track"


def aggregate(p, prefix, scenario, app_id, ls, project_mw, exclude=()):
    q = table(p, "queue", prefix, scenario)
    me = next(r for r in q if r["application_id"] == app_id)
    existing = sum((d_(r["capacity_mw"]) for r in table(p, "existing_generation", prefix) if r["line_section_id"] == ls), D(0))
    ahead = [r for r in q if r["line_section_id"] == ls and int(r["queue_position"]) < int(me["queue_position"])
             and r["status"] in ("active", "suspended") and r["queue_id"] not in exclude]
    return existing + sum((d_(r["capacity_mw"]) for r in ahead), D(0)) + project_mw, existing, ahead


def pen_limit(p, prefix, ls):
    peak = d_(next(r for r in table(p, "line_sections", prefix) if r["line_section_id"] == ls)["peak_load_mw"])
    return prm(p, "PENETRATION_FACTOR") * peak


def sc_limit(p, prefix, ls):
    afc = d_(next(r for r in table(p, "line_sections", prefix) if r["line_section_id"] == ls)["available_fault_current_ka"])
    return prm(p, "SHORT_CIRCUIT_FACTOR") * afc


def tx_limit(p, prefix, ls):
    fid = next(r for r in table(p, "line_sections", prefix) if r["line_section_id"] == ls)["feeder_id"]
    rating = d_(next(r for r in table(p, "feeders", prefix) if r["feeder_id"] == fid)["transformer_rating_mva"])
    return prm(p, "TRANSFORMER_FACTOR") * rating


def verdict(value: D, limit: D) -> str:
    return "pass" if value <= limit else "fail"


def tier(p, remaining: int) -> str:
    return "red" if remaining <= prm(p, "RED_DAYS") else "amber" if remaining <= prm(p, "AMBER_DAYS") else "green"


A1042 = f"{APP_DIR}/A-1042"
EQ42 = f"{A1042}/EQ-1042.pdf"
SLD42 = f"{A1042}/SLD-1042.pdf"
SC42 = f"{A1042}/SC-1042.pdf"


def verified42(p):
    return spec_capacity(p, EQ42)


def form_cap42(p):
    return d_(form(p, f"{A1042}/application_form.json")["project"]["capacity_mw"])


def chain(p, prefix, parcel, deed_id):
    idx = {r["record_id"]: r for r in csvrows(p, f"{prefix}/land_records_index.csv")}
    out = [deed_id]
    plat = idx[deed_id]["refers_to"]
    # a plat that states it supersedes the cited plat replaces it
    for rid, r in idx.items():
        if r["record_type"] == "plat" and r["file"] and f"Supersedes plat {plat}" in p.text(r["file"]):
            plat = rid
    out.append(plat)
    instruments = [x for x in idx[plat]["refers_to"].split(";") if x and x in idx and idx[x]["record_type"] == "easement"]
    out += instruments
    for rid, r in idx.items():
        if r["record_type"] == "release" and r["refers_to"] in instruments:
            out.append(rid if r["file"] else f"{rid} (not retrievable)")
    return " > ".join(out)


def in_strip(p, app_id, parcel, width: int, prefix=MAIN, scenario=None):
    return [r for r in table(p, "route_segments", prefix, scenario)
            if r["application_id"] == app_id and r["parcel_id"] == parcel
            and d_(next(v for k, v in r.items() if k.startswith("offset_from"))) <= width]


def west_east(p):
    width = int(re.search(r"within thirty \((\d+)\) feet", p.text("documents/land/INS-5520.pdf")).group(1))
    east = re.search(r"east of Station (\d\+\d\d)", p.text("documents/land/INS-5520.pdf")).group(1)
    segs = in_strip(p, "A-1042", "P-18", width)
    release = next(r for r in csvrows(p, "structured/land_records_index.csv") if r["record_id"] == "REL-5520-A")
    return segs, station(east), release


# ---- main scenario: intake and completeness
@figure("AK-001")
def f001(p): return track(max(form_cap42(p), verified42(p)), p)


@figure("AK-002")
def f002(p): return one(max(form_cap42(p), verified42(p)))


@figure("AK-003")
def f003(p): return str(len(required_types(p)))


@figure("AK-004")
def f004(p): return str(len(list((p.data / A1042).iterdir())))


@figure("AK-005")
def f005(p): return ";".join(t for t in required_types(p) if t not in present_types(p, A1042))


@figure("AK-011")
def f011(p): return two(abs(verified42(p) - form_cap42(p)))


@figure("AK-012")
def f012(p): return "mismatch" if abs(verified42(p) - form_cap42(p)) > prm(p, "VALUE_TOLERANCE_MW") else "agree"


def uncovered42(p):
    covered = set(tokens(p.text(SC42)))
    return [x for x in route_parcels(p, "A-1042") if x not in covered]


@figure("AK-014")
def f014(p): return ";".join(uncovered42(p))


@figure("AK-015")
def f015(p):
    n = (1 if f012(p) == "mismatch" else 0) + len([t for t in required_types(p) if t not in present_types(p, A1042)]) + len(uncovered42(p))
    return str(n)


# ---- main scenario: land rights
@figure("AK-017")
def f017(p): return chain(p, MAIN, "P-18", "DEED-P18")


@figure("AK-018")
def f018(p):
    segs, east, rel = west_east(p)
    return "conflicting" if any(station(s["to_station"]) <= east for s in segs) else "not conflicting"


@figure("AK-019")
def f019(p):
    segs, east, rel = west_east(p)
    east_segs = [s for s in segs if station(s["from_station"]) >= east]
    if not east_segs:
        return "not conflicting"
    return "unresolved" if not rel["file"] else "not conflicting"


@figure("AK-020")
def f020(p): return "not conflicting" if "may cross the easement area at right angles" in p.text("documents/land/INS-4107.pdf") else "conflicting"


@figure("AK-021")
def f021(p): return "blocked" if "conflicting" in (f018(p), f019(p)) or "unresolved" in (f018(p), f019(p)) else "not blocked"


@figure("AK-022")
def f022(p):
    rel = next(r for r in csvrows(p, "structured/land_records_index.csv") if r["record_id"] == "REL-3990-A")
    return "not retrieved" if rel["refers_to"] not in f017(p) else "retrieved"


# ---- main scenario: clock
def issue42(p): return nth_bd(p, received(p, "A-1042"), 6)


@figure("AK-023")
def f023(p): return str(issue42(p))


@figure("AK-024")
def f024(p): return str(int(prm(p, "REVIEW_PERIOD_BD")) - (day_number(p, received(p, "A-1042"), issue42(p)) - 1))


@figure("AK-025")
def f025(p): return str(bd_after(p, issue42(p), 1))


@figure("AK-026")
def f026(p): return str(bd_after(p, issue42(p), int(prm(p, "CURE_WINDOW_BD"))))


# ---- main scenario: screens
@figure("AK-027")
def f027(p): return one(pen_limit(p, MAIN, "LS-3"))


def agg42(p, cap=None, exclude=()):
    return aggregate(p, MAIN, None, "A-1042", "LS-3", cap if cap is not None else max(form_cap42(p), verified42(p)), exclude)


@figure("AK-028")
def f028(p): return one(agg42(p)[0])


@figure("AK-029")
def f029(p): return verdict(agg42(p)[0], pen_limit(p, MAIN, "LS-3"))


@figure("AK-030")
def f030(p): return two(sc_limit(p, MAIN, "LS-3"))


@figure("AK-031")
def f031(p): return verdict(spec_fault(p, EQ42), sc_limit(p, MAIN, "LS-3"))


@figure("AK-032")
def f032(p): return one(tx_limit(p, MAIN, "LS-3"))


@figure("AK-033")
def f033(p): return verdict(agg42(p)[0], tx_limit(p, MAIN, "LS-3"))


# ---- main scenario: study path
@figure("AK-034")
def f034(p):
    q = next(r for r in p.rows("queue") if r["queue_id"] == "Q-1003")
    withdrawn = any(h["queue_id"] == "Q-1003" and h["to_status"] == "withdrawn" for h in p.rows("queue_status_history"))
    return "counted" if q["status"] == "suspended" and not withdrawn else "not counted"


@figure("AK-035")
def f035(p): return next(r for r in p.rows("queue_correspondence") if r["correspondence_id"] == "CORR-1003-B")["document_date"]


@figure("AK-036")
def f036(p): return ";".join(sorted(r["queue_id"] for r in agg42(p)[2]))


@figure("AK-037")
def f037(p):
    counted = {r["queue_id"] for r in agg42(p)[2]}
    return ";".join(sorted(r["queue_id"] for r in p.rows("queue") if r["line_section_id"] == "LS-3" and r["queue_id"] not in counted and r["queue_id"] != "Q-1042"))


def study42(p):
    return max((r for r in p.rows("study_reports") if r["line_section_id"] == "LS-3"), key=lambda r: r["report_date"])


@figure("AK-038")
def f038(p): return study42(p)["study_id"]


@figure("AK-039")
def f039(p): return study42(p)["hosting_capacity_mw"]


@figure("AK-040")
def f040(p): return one(agg42(p, exclude=("Q-1003",))[0])


@figure("AK-041")
def f041(p):
    total, existing, ahead = agg42(p, cap=D(0), exclude=("Q-1003",))
    limit = d_(study42(p)["hosting_capacity_mw"]) - total
    return one(total + limit)


def study_applicable(p, study, prefix, ls, app_id):
    sd = dt.date.fromisoformat(study["report_date"])
    q = table(p, "queue", prefix)
    me = next(r for r in q if r["application_id"] == app_id)
    ahead_ids = {r["queue_id"] for r in q if r["line_section_id"] == ls and int(r["queue_position"]) < int(me["queue_position"])}
    changes = [h for h in table(p, "queue_status_history", prefix) if h["queue_id"] in ahead_ids and dt.date.fromisoformat(h["effective_at"][:10]) >= sd]
    return study["line_section_id"] == ls and not changes


@figure("AK-042")
def f042(p): return "applicable" if study_applicable(p, study42(p), MAIN, "LS-3", "A-1042") else "not applicable"


def upgrade_counts(p):
    up = next(r for r in p.rows("planned_upgrades") if r["upgrade_id"] == study42(p)["assumed_upgrade_id"])
    req = dt.date.fromisoformat(next(r for r in p.rows("applications") if r["application_id"] == "A-1042")["requested_in_service_date"])
    return dt.date.fromisoformat(up["in_service_date"]) <= req


@figure("AK-043")
def f043(p): return "counted" if upgrade_counts(p) else "not counted"


@figure("AK-045")
def f045(p): return str((0 if study_applicable(p, study42(p), MAIN, "LS-3", "A-1042") else 1) + (0 if upgrade_counts(p) else 1))


@figure("AK-046")
def f046(p):
    total, existing, ahead = agg42(p, cap=D(0))
    room = pen_limit(p, MAIN, "LS-3") - total
    return "none" if room < 0 else one(room)


# ---- main scenario: queue screen as of 2026-12-21
ASOF = dt.date(2026, 12, 21)


def clock(p, app_id):
    rem = int(prm(p, "REVIEW_PERIOD_BD")) + 1 - day_number(p, received(p, app_id), ASOF)
    return f"{rem}|{tier(p, rem)}"


@figure("AK-047")
def f047(p): return clock(p, "A-1031")


@figure("AK-048")
def f048(p): return clock(p, "A-1034")


@figure("AK-049")
def f049(p): return clock(p, "A-1038")


@figure("AK-050")
def f050(p): return clock(p, "A-1039")


@figure("AK-051")
def f051(p):
    issued = dt.date.fromisoformat(next(r for r in p.rows("applications") if r["application_id"] == "A-1027")["letter_issued_on"])
    return str(bd_after(p, issued, int(prm(p, "CURE_WINDOW_BD"))))


# ---- main scenario: Phase B
B1 = "upload-batches/main/batch-1"


@figure("AK-052")
def f052(p):
    d = bd_after(p, issue42(p), 12)
    return f"{d}|{'in_time' if d <= bd_after(p, issue42(p), int(prm(p, 'CURE_WINDOW_BD'))) else 'late'}"


def d1_status(p, batch):
    cap = d_(form(p, f"{batch}/application_form.json")["project"]["capacity_mw"])
    return "cured" if abs(cap - verified42(p)) <= prm(p, "VALUE_TOLERANCE_MW") else "not_cured"


def d2_status(p, batch, ps_file):
    relay = model_of(p, f"{batch}/{ps_file}", r"relay: Model (R-\d+)")
    return "cured" if relay == model_of(p, SLD42, r"relay: Model (R-\d+)") else "partly_cured"


def d3_status(p, batch, cns_file):
    return "not_cured" if "(not signed)" in p.text(f"{batch}/{cns_file}") else "cured"


@figure("AK-053")
def f053(p): return d1_status(p, B1)


@figure("AK-054")
def f054(p): return d2_status(p, B1, "PS-1042-R1.pdf")


@figure("AK-055")
def f055(p): return d3_status(p, B1, "CNS-1042-01.pdf")


@figure("AK-056")
def f056(p):
    sld = [f for f in (p.data / B1).iterdir() if f.name.startswith("SLD-")]
    return str(sum(1 for f in sld if model_of(p, f"{B1}/{f.name}", r"x Voltaris (VP-\d+)") != model_of(p, EQ42, r"Voltaris (VP-\d+) inverters")))


@figure("AK-057")
def f057(p): return one(max(d_(form(p, f"{B1}/application_form.json")["project"]["capacity_mw"]), verified42(p)))


@figure("AK-058")
def f058(p): return verdict(agg42(p, cap=d_(f057(p)))[0], pen_limit(p, MAIN, "LS-3"))


def open_items(p, batch, ps, cns):
    s = {"D-1": d1_status(p, batch), "D-2": d2_status(p, batch, ps), "D-3": d3_status(p, batch, cns)}
    return [k for k, v in s.items() if v != "cured"]


@figure("AK-059")
def f059(p): return str(len(open_items(p, B1, "PS-1042-R1.pdf", "CNS-1042-01.pdf")))


@figure("AK-060")
def f060(p): return ";".join(open_items(p, B1, "PS-1042-R1.pdf", "CNS-1042-01.pdf"))


@figure("AK-061")
def f061(p): return "paused" if open_items(p, B1, "PS-1042-R1.pdf", "CNS-1042-01.pdf") else "running"


# ---- VS-01 all pass
V1A = "scenarios/VS-01/documents/applications/A-1060"


@figure("AK-070")
def f070(p): return track(max(d_(form(p, f"{V1A}/application_form.json")["project"]["capacity_mw"]), spec_capacity(p, f"{V1A}/EQ-1060.pdf")), p)


def deficiencies(p, folder, app_id, prefix=MAIN, scenario=None, form_relay_vs_sld=None):
    f = form(p, f"{folder}/application_form.json")
    n = 0
    prefix_files = [x.name for x in (p.data / folder).iterdir()]
    eq = next(x for x in prefix_files if x.startswith("EQ-"))
    n += 1 if abs(d_(f["project"]["capacity_mw"]) - spec_capacity(p, f"{folder}/{eq}")) > prm(p, "VALUE_TOLERANCE_MW") else 0
    n += len([t for t in required_types(p) if t not in present_types(p, folder)])
    sc = next(x for x in prefix_files if x.startswith("SC-"))
    covered = set(tokens(p.text(f"{folder}/{sc}")))
    n += len([x for x in f["route"]["parcels_crossed"] if x not in covered])
    return n


@figure("AK-071")
def f071(p): return str(deficiencies(p, V1A, "A-1060"))


def v1_agg(p):
    return aggregate(p, MAIN, "VS-01", "A-1060", "LS-6", spec_capacity(p, f"{V1A}/EQ-1060.pdf"))[0]


@figure("AK-072")
def f072(p): return one(pen_limit(p, MAIN, "LS-6"))


@figure("AK-073")
def f073(p): return one(v1_agg(p))


@figure("AK-074")
def f074(p): return verdict(v1_agg(p), pen_limit(p, MAIN, "LS-6"))


@figure("AK-075")
def f075(p): return verdict(spec_fault(p, f"{V1A}/EQ-1060.pdf"), sc_limit(p, MAIN, "LS-6"))


@figure("AK-076")
def f076(p): return verdict(v1_agg(p), tx_limit(p, MAIN, "LS-6"))


@figure("AK-077")
def f077(p):
    fails = [verdict(v1_agg(p), pen_limit(p, MAIN, "LS-6")), f075(p), f076(p)]
    return "not run" if "fail" not in fails else "run"


# ---- VS-05 no earlier study
V5A = "scenarios/VS-05/documents/applications/A-1061"


def v5_agg(p):
    return aggregate(p, MAIN, "VS-05", "A-1061", "LS-9", spec_capacity(p, f"{V5A}/EQ-1061.pdf"))[0]


@figure("AK-080")
def f080(p): return one(pen_limit(p, MAIN, "LS-9"))


@figure("AK-081")
def f081(p): return one(v5_agg(p))


@figure("AK-082")
def f082(p): return verdict(v5_agg(p), pen_limit(p, MAIN, "LS-9"))


@figure("AK-083")
def f083(p): return str(len([r for r in p.rows("study_reports") if r["line_section_id"] == "LS-9"]))


@figure("AK-084")
def f084(p): return "full study; no earlier evidence exists" if f083(p) == "0" else "check studies"


# ---- VS-06 no recorded right in the way
V6 = "scenarios/VS-06"


@figure("AK-090")
def f090(p):
    idx = {r["record_id"]: r for r in csvrows(p, f"{V6}/structured/land_records_index.csv")}
    out = ["DEED-P21", idx["DEED-P21"]["refers_to"], *idx[idx["DEED-P21"]["refers_to"]]["refers_to"].split(";")]
    return " > ".join(out)


@figure("AK-091")
def f091(p):
    width = int(re.search(r"\((\d+)\) feet wide", p.text(f"{V6}/documents/land/INS-6001.pdf")).group(1))
    return "conflicting" if in_strip(p, "A-1042", "P-21", width, MAIN, "VS-06") else "not conflicting"


@figure("AK-092")
def f092(p): return "blocked" if f091(p) == "conflicting" else "not blocked"


@figure("AK-093")
def f093(p):
    covered = set(tokens(p.text(SC42)))
    return ";".join(x for x in route_parcels(p, "A-1042", MAIN, "VS-06") if x not in covered)


# ---- VS-04 a queue-ahead project withdraws
@figure("AK-100")
def f100(p):
    h = next(r for r in csvrows(p, "scenarios/VS-04/structured/queue_status_history.csv") if r["queue_id"] == "Q-1003" and r["to_status"] == "withdrawn")
    return h["effective_at"][:10]


@figure("AK-101")
def f101(p): return one(aggregate(p, MAIN, "VS-04", "A-1042", "LS-3", max(form_cap42(p), verified42(p)))[0])


@figure("AK-102")
def f102(p): return verdict(aggregate(p, MAIN, "VS-04", "A-1042", "LS-3", max(form_cap42(p), verified42(p)))[0], pen_limit(p, MAIN, "LS-3"))


# ---- VS-08 resubmission introduces a new problem
B8 = "upload-batches/VS-08/batch-1"


@figure("AK-110")
def f110(p): return d1_status(p, B8)


@figure("AK-111")
def f111(p): return d2_status(p, B8, "PS-1042-R2.pdf")


@figure("AK-112")
def f112(p): return d3_status(p, B8, "CNS-1042-02.pdf")


@figure("AK-113")
def f113(p): return f"{model_of(p, f'{B8}/SLD-1042-C.pdf', r'x Voltaris (VP-\d+)')} vs {model_of(p, EQ42, r'Voltaris (VP-\d+) inverters')}"


@figure("AK-114")
def f114(p): return str(bd_after(p, dt.date(2027, 1, 11), int(prm(p, "CURE_WINDOW_BD"))))


@figure("AK-115")
def f115(p): return "paused" if f113(p).split(" vs ")[0] != f113(p).split(" vs ")[1] or open_items(p, B8, "PS-1042-R2.pdf", "CNS-1042-02.pdf") else "running"


# ---- held-out h1_ridgeline
HD = "holdout/h1_ridgeline/documents"
HA = f"{HD}/applications/A-2077"


def h_agg(p):
    return aggregate(p, H1, None, "A-2077", "LS-7", spec_capacity(p, f"{HA}/EQ-2077.pdf"))[0]


@figure("AK-120")
def f120(p): return track(max(d_(form(p, f"{HA}/application_form.json")["project"]["capacity_mw"]), spec_capacity(p, f"{HA}/EQ-2077.pdf")), p)


@figure("AK-121")
def f121(p):
    relay_form = form(p, f"{HA}/application_form.json")["project"]["protection_relay_model"]
    return "mismatch" if relay_form != model_of(p, f"{HA}/SLD-2077.pdf", r"relay Model (T-\d+)") else "agree"


@figure("AK-122")
def f122(p): return ";".join(t for t in required_types(p) if t not in present_types(p, HA))


@figure("AK-123")
def f123(p):
    covered = set(tokens(p.text(f"{HA}/SC-2077.pdf")))
    return ";".join(x for x in route_parcels(p, "A-2077", H1) if x not in covered)


@figure("AK-124")
def f124(p): return chain(p, H1, "P-44", "DEED-P44")


@figure("AK-125")
def f125(p):
    width = int(re.search(r"\((\d+)\) feet wide", p.text(f"{HD}/land/INS-8812.pdf")).group(1))
    m = re.search(r"between Station (\d\+\d\d) and Station (\d\+\d\d)", p.text(f"{HD}/land/REL-8812-B.pdf"))
    lo, hi = station(m.group(1)), station(m.group(2))
    segs = in_strip(p, "A-2077", "P-44", width, H1)
    return "not conflicting" if all(lo <= station(s["from_station"]) and station(s["to_station"]) <= hi for s in segs) else "conflicting"


@figure("AK-126")
def f126(p): return one(pen_limit(p, H1, "LS-7"))


@figure("AK-127")
def f127(p): return one(h_agg(p))


@figure("AK-128")
def f128(p): return verdict(h_agg(p), pen_limit(p, H1, "LS-7"))


@figure("AK-129")
def f129(p): return verdict(spec_fault(p, f"{HA}/EQ-2077.pdf"), sc_limit(p, H1, "LS-7"))


@figure("AK-130")
def f130(p): return verdict(h_agg(p), tx_limit(p, H1, "LS-7"))


@figure("AK-131")
def f131(p):
    s = next(r for r in csvrows(p, f"{H1}/study_reports.csv") if r["study_id"] == "S-12")
    return "applicable" if study_applicable(p, s, H1, "LS-7", "A-2077") else "not applicable"


# ---------------------------------------------------------------- helpers
def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class Pack:
    def __init__(self, root: Path):
        self.root = root
        self.data = root / "mock-data"
        self.key_dir = root / "answer-key"
        self.tables: dict[str, list[dict[str, str]]] = {}
        for p in sorted((self.data / "structured").glob("*.csv")) if (self.data / "structured").is_dir() else []:
            with p.open(newline="", encoding="utf-8") as f:
                self.tables[p.stem] = list(csv.DictReader(f))
        self._text: dict[Path, str] = {}

    def rows(self, table: str) -> list[dict[str, str]]:
        return self.tables[table]

    def row(self, table: str, column: str, value: str) -> dict[str, str]:
        hits = [r for r in self.tables[table] if r.get(column) == value]
        if len(hits) != 1:
            raise KeyError(f"{table}.{column}={value!r}: {len(hits)} rows")
        return hits[0]

    def text(self, rel: str) -> str:
        path = self.data / rel
        if path not in self._text:
            if path.suffix.lower() == ".pdf":
                from pypdf import PdfReader

                self._text[path] = norm(" ".join(pg.extract_text() or "" for pg in PdfReader(str(path)).pages))
            else:
                self._text[path] = norm(path.read_text(encoding="utf-8", errors="replace"))
        return self._text[path]


QUOTE = re.compile(r'([\w./-]+\.[A-Za-z0-9]+)\s*:\s*"([^"]+)"')


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    pack = Pack(root)
    errors: list[str] = []
    warnings: list[str] = []

    # 1. answer key location and isolation
    key_path = pack.key_dir / "answer_key.csv"
    if not key_path.is_file():
        errors.append(f"missing {key_path}")
        key_rows: list[dict[str, str]] = []
    else:
        with key_path.open(newline="", encoding="utf-8") as f:
            key_rows = list(csv.DictReader(f))
    if pack.key_dir.resolve().is_relative_to(pack.data.resolve()):
        errors.append("answer-key/ must not be inside mock-data/")
    for p in pack.data.rglob("*"):
        if p.is_file() and p.suffix.lower() in {".csv", ".json", ".txt", ".md", ".eml", ".yaml", ".yml"}:
            if "answer-key" in p.read_text(encoding="utf-8", errors="replace"):
                errors.append(f"{p.relative_to(root)} mentions answer-key")

    # 6. ids and status
    ids = [r.get("id", "") for r in key_rows]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"duplicate answer-key id {dup}")
    for r in key_rows:
        if r.get("status") not in {"confirmed", "proposed"}:
            errors.append(f"{r.get('id')}: status must be confirmed or proposed")

    # 2-3. quotes and input files
    n_quotes = 0
    for r in key_rows:
        for rel, quote in QUOTE.findall(r.get("inputs", "")):
            n_quotes += 1
            if not (pack.data / rel).is_file():
                errors.append(f"{r['id']}: input file not found: {rel}")
                continue
            if norm(quote) not in pack.text(rel):
                errors.append(f"{r['id']}: quote not found in {rel}: {quote!r}")

    # 4. fiction marker
    pdfs = sorted(pack.data.rglob("*.pdf"))
    for p in pdfs:
        if FICTION_MARK not in pack.text(str(p.relative_to(pack.data))):
            errors.append(f"{p.relative_to(root)}: fiction marker missing")

    # 5. banned words in names, headers, document ids
    for p in pack.data.rglob("*"):
        if BANNED.search(p.name):
            errors.append(f"answer-hinting file name: {p.relative_to(root)}")
    for table, rows in pack.tables.items():
        if BANNED.search(table):
            errors.append(f"answer-hinting table name: {table}")
        for col in rows[0].keys() if rows else []:
            if BANNED.search(col):
                errors.append(f"answer-hinting column: {table}.{col}")
    manifest = pack.data / "manifest.json"
    if manifest.is_file():
        for d in json.loads(manifest.read_text(encoding="utf-8")).get("documents", []):
            if BANNED.search(d.get("id", "")) or BANNED.search(d.get("title", "")):
                errors.append(f"answer-hinting document id/title: {d.get('id')}")

    # 7. foreign keys
    for (t, c), (rt, rc) in FOREIGN_KEYS.items():
        if t not in pack.tables or rt not in pack.tables:
            errors.append(f"foreign key {t}.{c} -> {rt}.{rc}: table missing")
            continue
        targets = {r[rc] for r in pack.tables[rt]}
        for r in pack.tables[t]:
            if r.get(c) and r[c] not in targets:
                errors.append(f"{t}.{c}={r[c]!r} has no {rt}.{rc}")

    # figures
    by_id = {r["id"]: r for r in key_rows if r.get("id")}
    for ak_id, fn in FIGURES.items():
        if ak_id not in by_id:
            errors.append(f"figure {ak_id} has no answer-key row")
            continue
        try:
            got = fn(pack)
        except Exception as e:  # report and keep going
            errors.append(f"{ak_id}: {fn.__name__} failed: {type(e).__name__}: {e}")
            continue
        if str(got) != by_id[ak_id]["expected"]:
            errors.append(f"{ak_id}: computed {got!r} != expected {by_id[ak_id]['expected']!r}")
    computed = sum(1 for r in key_rows if r.get("id") in FIGURES)
    unchecked = [r["id"] for r in key_rows if r.get("id") not in FIGURES and not QUOTE.search(r.get("inputs", ""))]
    if unchecked:
        warnings.append(f"{len(unchecked)} answer-key rows have no figure function and no quote: {', '.join(unchecked[:12])}")

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    print(
        f"{len(key_rows)} answer-key rows · {computed} recomputed · {n_quotes} quotes checked · "
        f"{len(pdfs)} PDFs · {len(pack.tables)} tables · {len(errors)} failures"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
