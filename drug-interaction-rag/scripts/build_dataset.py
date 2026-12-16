#!/usr/bin/env python3
"""Build the evaluation set from the DDInter CSV files.

Stage 1 (default):
  - parses all DDInter CSVs into data/processed/ddinter_pairs.csv
  - samples candidate pairs per severity into data/processed/sample_pairs.csv
  - writes the drug names to data/processed/sample_drugs.txt

Stage 2 (--finalise):
  - keeps sampled pairs where both drugs have an openFDA label
  - takes up to N pairs per severity into data/processed/test_set.csv

Usage (from project root):
  python scripts/build_dataset.py
  python scripts/fetch_fda_labels.py --drugs-file data/processed/sample_drugs.txt
  python scripts/build_dataset.py --finalise
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT        = Path(__file__).resolve().parents[1]
DDINTER_DIR = ROOT / "data/raw/ddinter"
FDA_JSON    = ROOT / "data/raw/fda_interactions.json"
PROC        = ROOT / "data/processed"

SEVERITY_MAP = {"major": "MAJOR", "moderate": "MODERATE", "minor": "MINOR"}
LEVELS       = ["MAJOR", "MODERATE", "MINOR"]
SAMPLE_PER_LEVEL = 12
FINAL_PER_LEVEL  = 8
SEED             = 42

COLUMN_CANDIDATES = {
    "drug_a":      ["druga", "drug1", "druganame"],
    "drug_b":      ["drugb", "drug2", "drugbname"],
    "severity":    ["level", "severity", "risklevel"],
    "description": ["description", "mechanism", "interactiondescription"],
}


def norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


def find_columns(fieldnames: list[str], path: Path) -> dict[str, str]:
    normalised = {norm_header(f): f for f in fieldnames}
    mapping = {}
    for key, candidates in COLUMN_CANDIDATES.items():
        hit = next((normalised[c] for c in candidates if c in normalised), None)
        if hit is None:
            sys.exit(
                f"ERROR {path.name}: no column found for '{key}'.\n"
                f"Headers in this file: {fieldnames}\n"
                f"Add the right name to COLUMN_CANDIDATES in this script."
            )
        mapping[key] = hit
    return mapping


def clean(s: str) -> str:
    return " ".join(s.split())


def load_ddinter() -> tuple[list[dict], Counter]:
    files = sorted(DDINTER_DIR.glob("ddinter_downloads_code_*.csv"))
    if not files:
        sys.exit(f"No DDInter CSVs found in {DDINTER_DIR}. Check the folder name.")

    rows: list[dict] = []
    dropped: Counter = Counter()
    for path in files:
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = find_columns(reader.fieldnames or [], path)
            for r in reader:
                a = clean(r[cols["drug_a"]]).lower()
                b = clean(r[cols["drug_b"]]).lower()
                if not a or not b or a == b:
                    dropped["bad drug name"] += 1
                    continue
                raw_sev = clean(r[cols["severity"]]).lower()
                sev = SEVERITY_MAP.get(raw_sev)
                if sev is None:
                    dropped[f"severity '{raw_sev or 'empty'}'"] += 1
                    continue
                rows.append({
                    "drug_a": a, "drug_b": b, "severity": sev,
                    "description": clean(r[cols["description"]]),
                    "source_file": path.name,
                })
    print(f"Read {len(files)} files, {len(rows)} usable rows")
    return rows, dropped


def dedupe_pairs(rows: list[dict]) -> tuple[list[dict], int]:
    """One row per unordered pair. Pairs with conflicting severities are dropped."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        groups[tuple(sorted((r["drug_a"], r["drug_b"])))].append(r)

    pairs, conflicts = [], 0
    for (a, b), recs in groups.items():
        if len({r["severity"] for r in recs}) > 1:
            conflicts += 1
            continue
        best = max(recs, key=lambda r: len(r["description"]))
        pairs.append({
            "drug_a": a, "drug_b": b, "severity": best["severity"],
            "description": best["description"], "source_file": best["source_file"],
        })
    return pairs, conflicts


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def stage_one() -> None:
    rows, dropped = load_ddinter()
    pairs, conflicts = dedupe_pairs(rows)

    write_csv(PROC / "ddinter_pairs.csv", pairs,
              ["drug_a", "drug_b", "severity", "description", "source_file"])

    rng = random.Random(SEED)
    sample = []
    for level in LEVELS:
        pool = [p for p in pairs if p["severity"] == level]
        sample += rng.sample(pool, min(SAMPLE_PER_LEVEL, len(pool)))
    write_csv(PROC / "sample_pairs.csv", sample,
              ["drug_a", "drug_b", "severity", "description", "source_file"])

    drugs = sorted({d for p in sample for d in (p["drug_a"], p["drug_b"])})
    (PROC / "sample_drugs.txt").write_text("\n".join(drugs) + "\n", encoding="utf-8")

    print(f"Unique pairs:           {len(pairs)}")
    print(f"Conflicting pairs:      {conflicts} (dropped)")
    print("Pairs per severity:     " + ", ".join(
        f"{lvl}={sum(p['severity'] == lvl for p in pairs)}" for lvl in LEVELS))
    print(f"Dropped rows:           {dict(dropped) or 'none'}")
    print(f"Sampled pairs:          {len(sample)}  ({len(drugs)} unique drugs)")
    print(f"\nNext: python scripts/fetch_fda_labels.py --drugs-file {PROC / 'sample_drugs.txt'}")


def stage_two() -> None:
    if not FDA_JSON.exists():
        sys.exit(f"{FDA_JSON} not found. Run fetch_fda_labels.py first.")
    labelled = {e["drug"].lower() for e in json.loads(FDA_JSON.read_text(encoding="utf-8"))}

    with (PROC / "sample_pairs.csv").open(newline="", encoding="utf-8") as f:
        sample = list(csv.DictReader(f))

    rng = random.Random(SEED)
    final = []
    for level in LEVELS:
        usable = [
            p for p in sample
            if p["severity"] == level
            and p["drug_a"] in labelled and p["drug_b"] in labelled
        ]
        chosen = rng.sample(usable, min(FINAL_PER_LEVEL, len(usable)))
        if len(chosen) < FINAL_PER_LEVEL:
            print(
                f"WARNING {level}: only {len(chosen)} of {FINAL_PER_LEVEL} pairs have both labels. "
                f"Increase SAMPLE_PER_LEVEL and re-run stage 1."
            )
        final += chosen

    test_rows = [{
        "drug_a": p["drug_a"], "drug_b": p["drug_b"],
        "severity": p["severity"], "source": f"DDInter {p['source_file']}",
    } for p in final]
    write_csv(PROC / "test_set.csv", test_rows, ["drug_a", "drug_b", "severity", "source"])

    print(f"Wrote {len(test_rows)} pairs to {PROC / 'test_set.csv'}")
    for level in LEVELS:
        print(f"  {level}: {sum(r['severity'] == level for r in test_rows)}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the evaluation set from DDInter.")
    ap.add_argument("--finalise", action="store_true", help="Stage 2: keep pairs with openFDA labels")
    args = ap.parse_args()
    stage_two() if args.finalise else stage_one()


if __name__ == "__main__":
    main()
