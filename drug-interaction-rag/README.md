# DrugCheck — RAG Drug Interaction Checker

[![RAG Score](https://img.shields.io/badge/RAG%20Score-not--run-lightgrey?style=flat-square&logo=amazonwebservices)](data/processed/eval_results.json)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Amazon Bedrock](https://img.shields.io/badge/Amazon%20Bedrock-Claude%20Sonnet-FF9900?style=flat-square&logo=amazonaws&logoColor=white)](https://aws.amazon.com/bedrock/)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev)

A production-grade **Retrieval-Augmented Generation (RAG)** system for clinical drug-drug interaction analysis, powered by Amazon Bedrock and peer-reviewed pharmacology literature.

---

## Architecture

```
                        ┌─────────────────────────────────────┐
  User Query            │           FastAPI Backend            │
  drug_a + drug_b  ───► │                                     │
                        │  ┌─────────────┐  ┌──────────────┐  │
                        │  │  Retriever  │  │  Generator   │  │
                        │  │             │  │              │  │
                        │  │ Titan Emb.  │  │ Claude       │  │
                        │  │ FAISS /     │  │ Sonnet-4-6   │  │
                        │  │ OpenSearch  │  │ (Bedrock)    │  │
                        │  └──────┬──────┘  └──────┬───────┘  │
                        │         │ top-5 chunks    │          │
                        │         └────────►────────┘          │
                        │              RAG Pipeline             │
                        │         ┌─────────────────┐          │
                        │         │  Redis Cache     │          │
                        │         │  PostgreSQL Log  │          │
                        │         └─────────────────┘          │
                        └─────────────────────────────────────┘
                                          │
                              Structured JSON Response
                          severity · mechanism · management
                          confidence_score · citations
```

---

## RAG Evaluation

> Run `python scripts/evaluate_rag.py` to regenerate the badge and metrics below.
> The badge URL is written to `data/processed/eval_results.json` after each run.

### Metrics

| Metric | Type | Description | Target |
|---|---|---|---|
| **Context Precision** | Retrieval | % of retrieved chunks that are relevant to the drug pair | ≥ 0.70 |
| **Context Recall** | Retrieval | % of expected relevant chunks that were retrieved | ≥ 0.65 |
| **MRR** | Retrieval | Mean Reciprocal Rank — rank of first relevant chunk | ≥ 0.70 |
| **Faithfulness** | Generation | Every claim in the answer is grounded in retrieved context (LLM-as-judge) | ≥ 0.80 |
| **Answer Relevance** | Generation | Cosine similarity between query embedding and answer embedding | ≥ 0.75 |
| **Severity Accuracy** | End-to-end | Exact match (1.0) or adjacent level (0.5) against 20 gold-standard pairs | ≥ 0.80 |

### Composite RAG Score

```
score = 0.15·precision + 0.15·recall + 0.10·MRR
      + 0.25·faithfulness + 0.20·answer_relevance + 0.15·severity_accuracy
```

### Running the evaluation

```bash
# Full evaluation (requires AWS credentials + an ingested FAISS / OpenSearch index)
python scripts/evaluate_rag.py

# Fast mode — retrieval metrics only, no AWS LLM calls
python scripts/evaluate_rag.py --no-llm

# Quick smoke test (first 5 pairs)
python scripts/evaluate_rag.py --cases 5 --no-llm

# Full run and auto-patch the badge in this README
python scripts/evaluate_rag.py --update-readme

# Custom output path
python scripts/evaluate_rag.py --out reports/eval_$(date +%Y%m%d).json
```

**Output:**
- Per-case table printed to console with pass/fail status per metric
- `data/processed/eval_results.json` — full metric breakdown, per-case results, badge URL
- `--update-readme` rewrites the RAG Score badge in this file automatically

**Note on `--no-llm` mode:**  
Faithfulness and Answer Relevance are shown as `n/a` and excluded from the composite score rather than being set to a fake value. The composite score in `--no-llm` mode is computed from retrieval metrics only (Precision 0.25, Recall 0.25, MRR 0.17, Severity 0.25 — renormalised).

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI 0.115 |
| LLM | Amazon Bedrock — Claude Sonnet 4-6 |
| Embeddings | Amazon Titan Embeddings v2 (1024-dim) |
| Vector Store | FAISS IndexFlatIP (local) / Amazon OpenSearch Serverless (AWS) |
| Knowledge Base | Amazon Bedrock Knowledge Bases (optional managed path) |
| Document Store | Amazon S3 |
| Database | PostgreSQL 16 (async SQLAlchemy) |
| Cache | Redis 7 |
| Rate Limiting | slowapi (30 req/min per IP) |
| Logging | structlog (JSON in prod, pretty in dev) |
| Frontend | React 18, Vite, TailwindCSS v3 |
| Evaluation | ragas 0.1, custom LLM-as-judge, cosine similarity |
| Deployment | Docker Compose, AWS |

---

## Quick Start

### 1. Configure

```bash
git clone <repo>
cd drug-interaction-rag
cp .env.example .env
# Edit .env — set AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION
```

### 2. Run with Docker Compose

```bash
docker-compose up --build
```

| Service | URL |
|---|---|
| Frontend | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| OpenAPI Docs | http://localhost:8000/docs |
| ReDoc | http://localhost:8000/redoc |

### 3. Local development (no Docker)

```bash
# Backend
pip install -r requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev   # http://localhost:3000
```

### 4. Ingest drug documents

Place `.pdf`, `.csv`, or `.json` files in `data/raw/`, then:

```bash
# Full ingestion with progress bars
python scripts/ingest_data.py --data-dir data/raw

# Dry run (no AWS calls — validates loader/chunker only)
python scripts/ingest_data.py --dry-run
```

Sample data is included in `data/raw/` for immediate testing:
- `sample_drugbank_interactions.csv` — 10 MAJOR/MODERATE/MINOR pairs
- `sample_knowledge_base.json` — 8 detailed interaction descriptions

### 5. Evaluate

```bash
python scripts/evaluate_rag.py
```

---

## API Reference

### POST `/api/v1/check-interaction`

```bash
curl -X POST http://localhost:8000/api/v1/check-interaction \
  -H "Content-Type: application/json" \
  -d '{"drug_a": "warfarin", "drug_b": "aspirin", "patient_context": "elderly, CKD stage 3"}'
```

**Response:**
```json
{
  "drug_a": "warfarin",
  "drug_b": "aspirin",
  "severity": "MAJOR",
  "severity_color": "#DC2626",
  "summary": "Co-administration significantly increases bleeding risk...",
  "mechanism": "Aspirin inhibits platelet aggregation via COX-1...",
  "clinical_effect": "Elevated risk of major haemorrhage, particularly GI bleeding.",
  "management": "Avoid unless benefit outweighs risk. Monitor INR weekly.",
  "recommendations": ["Consider acetaminophen as analgesic alternative"],
  "sources": ["sample_drugbank_interactions.csv"],
  "source_details": [{"title": "...", "excerpt": "...", "relevance_score": 0.91}],
  "confidence_score": 0.87,
  "cached": false,
  "disclaimer": "⚠️ Final clinical decisions require a licensed pharmacist.",
  "response_time_ms": 1240,
  "request_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6"
}
```

### GET `/api/v1/drugs/search?q=warfa`

Returns top-10 matching drugs from the 50+ drug catalogue with brand name, INN, drug class, and RxCUI.

### GET `/api/v1/history?severity=MAJOR&drug=warfarin&limit=20`

Paginated interaction log with optional severity and drug name filters.

### GET `/api/v1/health`

Deep health check — independently probes Redis and PostgreSQL with latency.

```json
{
  "status": "ok",
  "version": "1.0.0",
  "services": {
    "redis":    {"status": "ok", "latency_ms": 2},
    "database": {"status": "ok", "latency_ms": 5}
  }
}
```

---

## Project Structure

```
drug-interaction-rag/
├── backend/
│   └── app/
│       ├── api/routes/          # interaction · drugs · history · health
│       ├── ingestion/           # loader · chunker · indexer
│       ├── middleware/          # request_id (structlog context binding)
│       ├── models/              # Pydantic schemas · SQLAlchemy ORM
│       ├── rag/                 # embedder · retriever · generator · pipeline
│       ├── utils/               # logger (structlog) · cache (Redis) · db
│       ├── config.py            # pydantic-settings
│       └── main.py              # FastAPI app + lifespan
├── frontend/
│   └── src/
│       ├── api/client.js        # axios + interceptors
│       ├── components/          # DrugSearchBar · InteractionResult · SeverityBadge · ConfidenceMeter
│       └── pages/               # Home · History
├── scripts/
│   ├── ingest_data.py           # 4-stage ingestion with tqdm progress
│   └── evaluate_rag.py          # 6-metric RAG evaluation + ragas integration
├── data/
│   ├── raw/                     # Source documents (.csv · .pdf · .json)
│   └── processed/               # FAISS index · eval_results.json
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## Vector Store Options

| Mode | Config | When to use |
|---|---|---|
| `faiss` | `VECTOR_STORE_TYPE=faiss` | Local development, no AWS required |
| `bedrock_kb` | `VECTOR_STORE_TYPE=bedrock_kb` | Managed AWS — no self-hosted index |
| `opensearch` | `VECTOR_STORE_TYPE=opensearch` | AWS production with full control |

**Switching to OpenSearch:**
```bash
# .env
VECTOR_STORE_TYPE=opensearch
OPENSEARCH_ENDPOINT=<your-aoss-endpoint>
# Re-ingest
python scripts/ingest_data.py
```

---

## Severity Levels

| Level | Colour | Clinical Meaning |
|---|---|---|
| MAJOR | 🔴 `#DC2626` | Life-threatening or requires major intervention; may be contraindicated |
| MODERATE | 🟠 `#D97706` | Significant deterioration possible; monitor closely |
| MINOR | 🟡 `#CA8A04` | Minimally significant; manage or monitor |
| NONE | 🟢 `#16A34A` | No clinically meaningful interaction identified |

---

> **Disclaimer** — DrugCheck is for informational and educational purposes only.  
> Final clinical decisions must always be made by a licensed pharmacist or prescribing physician.
