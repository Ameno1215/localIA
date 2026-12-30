# Stack overview

> **Date**: 2026-11-16 · **Status**: up to date (`spark-duo` branch)

## In one sentence

Workstations talk to **Caddy** over HTTPS on Spark 1. Caddy sends chat and the coding agent to **LiteLLM** (keys, quotas, log), which calls the model served by **vLLM**, split across the two Sparks linked by a QSFP cable. Search in the standards goes through the **MCP docs** server (Qdrant + embeddings + reranker).

## Machines and services

```mermaid
flowchart LR
    subgraph postes["Team workstations"]
        nav["Browser"]
        oc["OpenCode<br/>(coding agent)"]
    end

    subgraph s1["Spark 1 · head"]
        caddy["Caddy<br/>443: API + MCP<br/>8443: Open WebUI"]
        owui["Open WebUI<br/>(web chat, accounts)"]
        litellm["LiteLLM<br/>(keys, quotas, routing)"]
        pg[("Postgres<br/>keys, spend, logs")]
        mcp["MCP docs<br/>(search in the standards)"]
        qdrant[("Qdrant<br/>vector index")]
        emb["bge-m3<br/>embeddings"]
        rer["bge-reranker"]
        vllm1["vLLM · Ray head<br/>half of the model"]
        prom["Prometheus<br/>+ GPU and machine exporters"]
    end

    subgraph s2["Spark 2 · worker"]
        vllm2["ray-worker<br/>other half of the model"]
        exp2["GPU and machine exporters"]
    end

    nav -->|"HTTPS :8443"| caddy
    oc -->|"HTTPS :443"| caddy
    caddy --> owui
    caddy -->|"/"| litellm
    caddy -->|"/mcp (token)"| mcp
    owui --> litellm
    owui --> mcp
    owui --> qdrant
    litellm --> pg
    litellm -->|"qwen-local, standards"| vllm1
    litellm -->|"bge-m3"| emb
    mcp --> qdrant
    mcp --> emb
    mcp --> rer
    vllm1 <==>|"QSFP cable<br/>NCCL over RDMA (TP=2)"| vllm2
    prom -.-> vllm1
    prom -.-> exp2
```

| Component | Role | Where to look |
|---|---|---|
| Caddy | The only open door on the network, HTTPS with an internal certificate | `config/Caddyfile.spark` |
| Open WebUI | Web chat with user accounts, MCP tools | `docker-compose.yml`, `services/open-webui/` |
| LiteLLM | OpenAI-compatible API for all clients: one key per person, quotas, request log | `config/litellm.yaml` |
| Postgres | LiteLLM's database | `docker-compose.yml` |
| MCP docs | `rechercher_docs` tool: hybrid search + reranking in `docs-internes/` | `services/mcp-docs/` |
| Qdrant | Vector index of the standards | `docker-compose.yml` |
| bge-m3, bge-reranker | Embeddings and reranker, served by vLLM in pooling mode on the GPU (TEI does not exist on ARM64) | `docker-compose.spark.yml` |
| vLLM | The model (active profile in `config/modeles-spark/`), split with tensor parallel across the two Sparks using Ray | `docker-compose.spark-duo.yml`, [SPARK-DUO.md](../../SPARK-DUO.md) |
| Prometheus | vLLM, GPU and machine metrics from both Sparks | `config/prometheus/` |

Point to remember: in duo mode, vLLM runs on the **host network** (required for Ray and NCCL over the cable). The other containers reach it through `host-gateway`.

## A coding agent request

```mermaid
sequenceDiagram
    autonumber
    participant OC as OpenCode (workstation)
    participant C as Caddy
    participant L as LiteLLM
    participant V as vLLM (Spark 1 + 2)
    participant M as MCP docs
    participant Q as Qdrant + embeddings + reranker

    OC->>C: POST /v1/chat/completions (personal key)
    C->>L: forwards
    L->>L: checks key and quota
    L->>V: request to qwen-local
    V-->>L: response (rechercher_docs tool call)
    L-->>OC: streamed response
    OC->>C: POST /mcp (MCP token)
    C->>M: rechercher_docs("…")
    M->>Q: hybrid search then reranking
    Q-->>M: ranked excerpts
    M-->>OC: excerpts + links to the sources
    OC->>C: new request with the excerpts
    C->>L: forwards
    L->>V: generates the final answer
    V-->>OC: response (via LiteLLM and Caddy)
```

## Lead: the annex server (untested)

Idea: move everything that is not the model to an x86 PC or server without a GPU, to leave the Sparks' memory to vLLM. Embeddings and reranker go back to CPU (TEI). How-to: [SERVEUR-ANNEXE.md](../../SERVEUR-ANNEXE.md) (`docker-compose.serveur.yml` on the server, `docker-compose.spark-annexe.yml` on Spark 1); detailed page: [cible-serveur-annexe.md](cible-serveur-annexe.md). Prometheus, the report and the evaluation also move to the server; the Sparks keep vLLM and their exporters (ports 8000, 9835, 9100 open to the server only).

```mermaid
flowchart LR
    postes["Workstations"] -->|HTTPS| srv

    subgraph srv["Annex server (x86, CPU)"]
        caddy["Caddy"] --> litellm["LiteLLM + Postgres"]
        caddy --> owui["Open WebUI"]
        caddy --> mcp["MCP docs"]
        mcp --> rag["Qdrant + TEI CPU<br/>embeddings, reranker"]
    end

    subgraph sparks["Spark 1 + Spark 2"]
        vllm["vLLM only<br/>(TP=2 over the cable)"]
    end

    litellm -->|"team network<br/>VLLM_API_BASE + key"| vllm
```

## Open questions

- Moving to 4 Sparks: one large model and one or two small ones, with a per-model load indicator (#17) and automatic routing by difficulty (#18).
- Is the annex server worth it, or is Spark 1 enough with `VLLM_GPU_UTIL=0.68`?
