"""GET /api/v1/drugs/search — typeahead drug name autocomplete."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.models.schemas import DrugSearchResult

router = APIRouter()

# ---------------------------------------------------------------------------
# Drug catalogue — 40+ common drugs with class and RxCUI
# Extend or replace this with a DB query / OpenFDA API call in production.
# ---------------------------------------------------------------------------
_DRUG_CATALOGUE: list[DrugSearchResult] = [
    # Anticoagulants
    DrugSearchResult(name="Warfarin",        generic_name="warfarin",          drug_class="Anticoagulant",           rxcui="11289"),
    DrugSearchResult(name="Apixaban",        generic_name="apixaban",          drug_class="Anticoagulant (DOAC)",    rxcui="1364430"),
    DrugSearchResult(name="Rivaroxaban",     generic_name="rivaroxaban",       drug_class="Anticoagulant (DOAC)",    rxcui="1114195"),
    DrugSearchResult(name="Dabigatran",      generic_name="dabigatran",        drug_class="Anticoagulant (DOAC)",    rxcui="1037042"),
    DrugSearchResult(name="Heparin",         generic_name="heparin",           drug_class="Anticoagulant",           rxcui="5224"),
    # Antiplatelets
    DrugSearchResult(name="Aspirin",         generic_name="acetylsalicylic acid", drug_class="Antiplatelet / NSAID", rxcui="1191"),
    DrugSearchResult(name="Clopidogrel",     generic_name="clopidogrel",       drug_class="Antiplatelet",            rxcui="32968"),
    DrugSearchResult(name="Ticagrelor",      generic_name="ticagrelor",        drug_class="Antiplatelet",            rxcui="1116632"),
    # Statins
    DrugSearchResult(name="Atorvastatin",    generic_name="atorvastatin",      drug_class="Statin",                  rxcui="83367"),
    DrugSearchResult(name="Simvastatin",     generic_name="simvastatin",       drug_class="Statin",                  rxcui="36567"),
    DrugSearchResult(name="Rosuvastatin",    generic_name="rosuvastatin",      drug_class="Statin",                  rxcui="301542"),
    DrugSearchResult(name="Pravastatin",     generic_name="pravastatin",       drug_class="Statin",                  rxcui="42463"),
    # ACE Inhibitors / ARBs
    DrugSearchResult(name="Lisinopril",      generic_name="lisinopril",        drug_class="ACE Inhibitor",           rxcui="29046"),
    DrugSearchResult(name="Ramipril",        generic_name="ramipril",          drug_class="ACE Inhibitor",           rxcui="35296"),
    DrugSearchResult(name="Enalapril",       generic_name="enalapril",         drug_class="ACE Inhibitor",           rxcui="3827"),
    DrugSearchResult(name="Losartan",        generic_name="losartan",          drug_class="ARB",                     rxcui="203160"),
    DrugSearchResult(name="Valsartan",       generic_name="valsartan",         drug_class="ARB",                     rxcui="69749"),
    # Beta-blockers
    DrugSearchResult(name="Metoprolol",      generic_name="metoprolol",        drug_class="Beta-Blocker",            rxcui="41493"),
    DrugSearchResult(name="Atenolol",        generic_name="atenolol",          drug_class="Beta-Blocker",            rxcui="1202"),
    DrugSearchResult(name="Carvedilol",      generic_name="carvedilol",        drug_class="Beta-Blocker",            rxcui="20352"),
    DrugSearchResult(name="Bisoprolol",      generic_name="bisoprolol",        drug_class="Beta-Blocker",            rxcui="19484"),
    # Calcium Channel Blockers
    DrugSearchResult(name="Amlodipine",      generic_name="amlodipine",        drug_class="CCB (Dihydropyridine)",   rxcui="17767"),
    DrugSearchResult(name="Verapamil",       generic_name="verapamil",         drug_class="CCB (Non-DHP)",           rxcui="11170"),
    DrugSearchResult(name="Diltiazem",       generic_name="diltiazem",         drug_class="CCB (Non-DHP)",           rxcui="3443"),
    # Antibiotics
    DrugSearchResult(name="Amoxicillin",     generic_name="amoxicillin",       drug_class="Antibiotic (Penicillin)", rxcui="723"),
    DrugSearchResult(name="Clarithromycin",  generic_name="clarithromycin",    drug_class="Antibiotic (Macrolide)",  rxcui="21212"),
    DrugSearchResult(name="Azithromycin",    generic_name="azithromycin",      drug_class="Antibiotic (Macrolide)",  rxcui="18631"),
    DrugSearchResult(name="Ciprofloxacin",   generic_name="ciprofloxacin",     drug_class="Antibiotic (FQ)",         rxcui="2551"),
    DrugSearchResult(name="Metronidazole",   generic_name="metronidazole",     drug_class="Antibiotic (Nitroimidazole)", rxcui="6922"),
    DrugSearchResult(name="Rifampicin",      generic_name="rifampicin",        drug_class="Antibiotic (Rifamycin)",  rxcui="9384"),
    DrugSearchResult(name="Linezolid",       generic_name="linezolid",         drug_class="Antibiotic (Oxazolidinone)", rxcui="190376"),
    # Diabetes
    DrugSearchResult(name="Metformin",       generic_name="metformin",         drug_class="Biguanide",               rxcui="6809"),
    DrugSearchResult(name="Insulin",         generic_name="insulin",           drug_class="Insulin",                 rxcui="5856"),
    DrugSearchResult(name="Sitagliptin",     generic_name="sitagliptin",       drug_class="DPP-4 Inhibitor",         rxcui="593411"),
    # PPIs / GI
    DrugSearchResult(name="Omeprazole",      generic_name="omeprazole",        drug_class="Proton Pump Inhibitor",   rxcui="7646"),
    DrugSearchResult(name="Pantoprazole",    generic_name="pantoprazole",      drug_class="Proton Pump Inhibitor",   rxcui="40790"),
    DrugSearchResult(name="Lansoprazole",    generic_name="lansoprazole",      drug_class="Proton Pump Inhibitor",   rxcui="17128"),
    # CNS / Psych
    DrugSearchResult(name="Sertraline",      generic_name="sertraline",        drug_class="SSRI",                    rxcui="36437"),
    DrugSearchResult(name="Fluoxetine",      generic_name="fluoxetine",        drug_class="SSRI",                    rxcui="41493"),
    DrugSearchResult(name="Escitalopram",    generic_name="escitalopram",      drug_class="SSRI",                    rxcui="321988"),
    DrugSearchResult(name="Lithium",         generic_name="lithium carbonate", drug_class="Mood Stabiliser",         rxcui="6448"),
    DrugSearchResult(name="Amiodarone",      generic_name="amiodarone",        drug_class="Antiarrhythmic",          rxcui="703"),
    DrugSearchResult(name="Digoxin",         generic_name="digoxin",           drug_class="Cardiac Glycoside",       rxcui="3407"),
    # Analgesics
    DrugSearchResult(name="Ibuprofen",       generic_name="ibuprofen",         drug_class="NSAID",                   rxcui="5640"),
    DrugSearchResult(name="Tramadol",        generic_name="tramadol",          drug_class="Opioid Analgesic",        rxcui="41493"),
    DrugSearchResult(name="Morphine",        generic_name="morphine",          drug_class="Opioid Analgesic",        rxcui="7052"),
    # Immunosuppressants
    DrugSearchResult(name="Methotrexate",    generic_name="methotrexate",      drug_class="Antimetabolite/DMARD",    rxcui="6851"),
    DrugSearchResult(name="Tacrolimus",      generic_name="tacrolimus",        drug_class="Calcineurin Inhibitor",   rxcui="107301"),
    DrugSearchResult(name="Cyclosporine",    generic_name="ciclosporin",       drug_class="Calcineurin Inhibitor",   rxcui="3008"),
    # Other
    DrugSearchResult(name="Sildenafil",      generic_name="sildenafil",        drug_class="PDE5 Inhibitor",          rxcui="261591"),
    DrugSearchResult(name="Levothyroxine",   generic_name="levothyroxine",     drug_class="Thyroid Hormone",         rxcui="10582"),
    DrugSearchResult(name="Hydroxychloroquine", generic_name="hydroxychloroquine", drug_class="Antimalarial/DMARD",  rxcui="5521"),
]

# Build a lowercase search index once at module load
_SEARCH_INDEX: list[tuple[str, str, DrugSearchResult]] = [
    (d.name.lower(), (d.generic_name or "").lower(), d)
    for d in _DRUG_CATALOGUE
]


@router.get(
    "/drugs/search",
    response_model=list[DrugSearchResult],
    summary="Typeahead drug name search",
    response_description="Up to 10 matching drug entries ordered by match quality",
    responses={
        400: {"description": "Query string too short or contains invalid characters"},
    },
)
async def search_drugs(
    q: str = Query(
        ...,
        min_length=1,
        max_length=100,
        description="Partial drug name (brand or generic). Minimum 1 character.",
        examples=["warfa"],
    ),
    limit: int = Query(10, ge=1, le=50, description="Maximum number of results to return"),
):
    """
    Case-insensitive substring search across brand names, generic (INN) names,
    and drug class labels.

    Results are ordered: exact prefix matches first, then substring matches.
    """
    q_lower = q.lower().strip()

    prefix_hits: list[DrugSearchResult] = []
    substr_hits: list[DrugSearchResult] = []

    for name, generic, drug in _SEARCH_INDEX:
        name_match    = q_lower in name
        generic_match = q_lower in generic
        class_match   = q_lower in (drug.drug_class or "").lower()

        if not (name_match or generic_match or class_match):
            continue

        if name.startswith(q_lower) or generic.startswith(q_lower):
            prefix_hits.append(drug)
        else:
            substr_hits.append(drug)

    ordered = prefix_hits + substr_hits
    return ordered[:limit]
