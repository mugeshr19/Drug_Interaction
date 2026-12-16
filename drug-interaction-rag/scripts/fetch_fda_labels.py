#!/usr/bin/env python3
"""Fetch the Drug Interactions section of FDA labels from openFDA.

Output: data/raw/fda_interactions.json

Usage (from project root):
  python scripts/fetch_fda_labels.py --drugs warfarin aspirin
  python scripts/fetch_fda_labels.py --drugs-file data/processed/sample_drugs.txt
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
API = "https://api.fda.gov/drug/label.json"


def _generic_matches(drug: str, generics: list[str]) -> bool:
    """Match 'warfarin' to 'WARFARIN SODIUM' but not to 'WARFARIN XYZ UNRELATED'."""
    for g in generics:
        g = g.lower().strip()
        if g == drug or g.startswith(drug + " "):
            return True
    return False


def fetch_label(drug: str) -> dict | None:
    params = {"search": f'openfda.generic_name:"{drug}"', "limit": 25}
    resp = requests.get(API, params=params, timeout=30)
    if resp.status_code == 404:          # openFDA returns 404 when nothing matches
        return None
    resp.raise_for_status()

    for label in resp.json().get("results", []):
        interactions = label.get("drug_interactions")
        generics = label.get("openfda", {}).get("generic_name", [])
        if interactions and _generic_matches(drug, generics):
            brands = label.get("openfda", {}).get("brand_name") or [drug]
            return {
                "drug": drug,
                "set_id": label.get("set_id"),
                "title": brands[0],
                "drug_interactions": " ".join(interactions),
            }
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--drugs", nargs="+")
    group.add_argument("--drugs-file", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "data/raw/fda_interactions.json")
    args = ap.parse_args()

    if args.drugs:
        drugs = [d.strip().lower() for d in args.drugs]
    else:
        drugs = [
            line.strip().lower()
            for line in args.drugs_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    results, missing = [], []
    for drug in drugs:
        entry = fetch_label(drug)
        if entry:
            results.append(entry)
            print(f"OK       {drug}  (set_id {entry['set_id']})")
        else:
            missing.append(drug)
            print(f"MISSING  {drug}")
        time.sleep(0.3)                  # stay under openFDA rate limits

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {len(results)} labels to {args.out}. Missing: {missing or 'none'}")


if __name__ == "__main__":
    main()
