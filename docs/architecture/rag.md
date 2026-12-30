# RAG: components and pipeline

> **Date**: 2026-12-18 · **Author**: Antonin (drafted with Claude) · **Status**: current (`spark-duo` branch)

## Summary

The RAG lets the LLM answer questions about the internal documents (standards and specifications) and cite the exact page. It is exposed as an MCP tool, `rechercher_docs`, that the model calls on its own. It is built from off-the-shelf components, plus a small service (`mcp-docs`, about 700 lines of Python with its Open WebUI filter) that holds the ingestion, search, citation and logging logic.

## Components used

| Role | Component | Notes |
|---|---|---|
| Vector database | Qdrant | Collection `docs_internes`. Postgres is used by LiteLLM only. |
| Embedding model | bge-m3 | Served through LiteLLM as `bge-m3`. |
| Reranker | bge-reranker-v2-m3 | Cross-encoder that re-scores query/passage pairs. |
| Model serving | TEI (CPU, x86) or vLLM pooling mode (GPU, Spark/ARM) | Selected by `RAG_BACKEND` (`tei` or `vllm`). TEI has no ARM64 image. |
| Gateway | LiteLLM | One endpoint for chat and embeddings (`config/litellm.yaml`). |
| UI | Open WebUI | Has a built-in RAG too (same Qdrant and bge-m3, see `docker-compose.yml`), but the MCP tool is the main path. |
| Tool protocol | MCP | Also used by OpenCode through Caddy (`/mcp`, token). |
| LLM with vision | the active vLLM model | Transcribes images during ingestion. |

## What our code adds

| Feature | Where | What it does |
|---|---|---|
| Ingestion | `services/mcp-docs/ingest.py` | Reads PDF, DOCX, MD and TXT. Word tables become Markdown tables, split into blocks that repeat the header row. Images, diagrams and scanned pages are transcribed by the vision LLM and indexed as text. Incremental runs; `VERSION` forces a re-index when extraction changes. |
| Search tool | `services/mcp-docs/server.py` | `rechercher_docs`: embed, Qdrant top 20, rerank, top 5. The tool description is generated from the files actually indexed. Also serves the PDFs and page excerpts. |
| Citations | `server.py` and `services/open-webui/filtre_sources.py` | Each excerpt carries a short reference `[a1b2c3d4]`. The model must cite it after each supported sentence. The Open WebUI filter resolves references via `/refs`, turns them into numbered links that open the PDF at the right page, replaces unknown references with "réf. inconnue", and writes a clean **Sources** list. Without the filter (OpenCode), the model writes the list itself. |
| RAG journal | `services/mcp-docs/journal.py` | Per-search timings (embed, Qdrant, rerank), vector and rerank scores, retained passages, unknown-reference counts. Question text is hashed by default (`RAG_LOG_QUESTIONS`). Used to compare models at equal index version. |
| Benchmark | `bench/rag.py`, `bench/donnees/questions_rag.jsonl`, `services/bench-public/rag_beir.py` | Latency under load (embeddings, rerank, Qdrant) and recall@5 on 28 French questions about the public GlobalPlatform Card Specification v2.3.1, with and without the reranker. BEIR (SciFact, FiQA, NFCorpus) as a public reference. |
| Deployment profiles | `docker-compose.spark.yml`, `docker-compose.serveur.yml` | Spark: embeddings and reranker on GPU through vLLM. Annex server (PR #27, untested on hardware): the same two models on CPU through TEI, to free GPU and cut rerank latency. |

## How it works

```mermaid
flowchart TD
  subgraph ingestion["Ingestion (offline, incremental)"]
    D["docs-internes: PDF / DOCX / MD / TXT"] --> X["Extraction: text, tables,<br/>images transcribed by the vision LLM"]
    X --> C["Chunks ~1200 chars, 200 overlap,<br/>paragraph-aware"]
    C --> E1["bge-m3 embeddings"]
    E1 --> Q[("Qdrant")]
  end
  subgraph query["Query time"]
    U["User (Open WebUI or OpenCode)"] --> L["LLM calls rechercher_docs"]
    L --> E2["bge-m3: embed the question"]
    E2 --> S["Qdrant: top 20 nearest chunks"]
    S --> R["Reranker: score the 20, keep top 5"]
    R --> P["5 excerpts + refs + links<br/>returned to the LLM"]
    P --> A["LLM answers, citing [ref]"]
    A --> F["Filter: refs become numbered links<br/>to the PDF page + Sources list"]
  end
  Q -.-> S
```

### Ingestion
1. **Extraction** per page (PDF) or in document order (DOCX: paragraphs, tables, images). Images under 100 px are ignored, repeated images (logos) are transcribed once. If the active model has no vision, images are marked pending and processed on the next run with a vision model.
2. **Chunking**: about 1200 characters (~300 tokens) with 200 overlap, cut on paragraph boundaries where possible. Each chunk keeps its source file and page.
3. **Embedding and storage**: bge-m3 vectors in Qdrant. Point IDs are deterministic (`uuid5` of `file#index`), so re-indexing overwrites instead of duplicating.

### Query
1. **Tool call**: the model decides to call `rechercher_docs` based on its description (list of indexed documents and topics). It is told not to call it for unrelated questions.
2. **Dense retrieval**: the question is embedded and Qdrant returns the 20 nearest chunks. Fast but approximate.
3. **Reranking**: the cross-encoder reads the question with each candidate and re-scores it. The top 5 are kept. On the 28-question set this moves recall@5 from 82 % to 93 %.
4. **Prompt**: the tool returns the 5 excerpts as `[réf id | file, p.N | link]` blocks, with instructions to cite each used excerpt, copy references exactly, never invent one, and claim nothing absent from the excerpts.
5. **Citation post-processing**: the filter checks each reference against Qdrant, then rewrites the answer with links and a Sources section.

## Known limits and next steps

- Rerank latency was too high in the load campaigns (p95 about 5 s at 20 candidates under load). Moving the reranker to the annex server CPU is the planned fix (PR #27).
- Dense retrieval only: there is no keyword (BM25) search, so exact identifiers and codes rely on the embedding model.
- Figures above come from the project notes (`docs/notes/2026-12-14-reference-duo.md`), not from new measurements.
