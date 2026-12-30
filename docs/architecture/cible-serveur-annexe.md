# Target architecture: application server + DGX Spark

> **Date**: 2026-11-16 · **Status**: **target** architecture, not yet deployed
>
> ⚠ This is not the stack running today. Today, everything runs on Spark 1 (and the model is split across two Sparks): see [vue-ensemble.md](vue-ensemble.md). This page describes the target with an x86 **annex server** that carries everything except the model (`docker-compose.serveur.yml`, untested).
>
> Formatted version (HTML, in English): [plateforme-cible.html](plateforme-cible.html). GitHub shows the source of an HTML file: to view it, download it ("Download raw file" button) and open it in a browser.

## In one sentence

A self-hosted AI platform (coding agent, search in internal standards through RAG, web chat) in **two tiers**: an x86 application server for access, applications and data, and an NVIDIA DGX Spark dedicated to inference. Everything is deployed with Docker Compose and runs offline once the models are downloaded.

## Diagram

```mermaid
flowchart TB
    oc["Developer workstations<br/>OpenCode"]
    nav["Browsers<br/>web chat"]

    subgraph srv["x86 application server"]
        caddy["Caddy · TLS, internal CA<br/>:443 API + MCP · :8443 chat"]
        subgraph net["Internal Docker network"]
            litellm["LiteLLM<br/>keys, quotas, logs"]
            owui["Open WebUI<br/>accounts, history"]
            mcp["MCP docs-internes<br/>search, read-only"]
            pg[("PostgreSQL")]
            qdrant[("Qdrant")]
            tei["TEI CPU ×2<br/>bge-m3, reranker"]
        end
    end

    subgraph spark["DGX Spark"]
        vllm["vLLM :8000 · qwen-local<br/>Nemotron 3.5 Super 120B NVFP4"]
    end

    oc -->|"HTTPS :443<br/>/v1 and /mcp"| caddy
    nav -->|"HTTPS :8443"| caddy
    caddy --> litellm
    caddy --> mcp
    caddy --> owui
    owui -.-> litellm
    owui --> tei
    litellm --> pg
    mcp --> qdrant
    mcp --> tei
    litellm ==>|"HTTP :8000<br/>Bearer VLLM_API_KEY"| vllm
    mcp -.->|"images at indexing time"| vllm
```

Everything stays inside the internal network: no Internet access is needed in operation. Versions, ports and roles of each component are in the tables below.

## Network flows

| Source | Destination | Port | Protocol | Authentication |
|---|---|---|---|---|
| Workstations (OpenCode) | Server · Caddy | 443 | HTTPS `/v1` | Personal LiteLLM key (`sk-…`), revocable |
| Workstations (OpenCode) | Server · Caddy | 443 | HTTPS `/mcp` | Team Bearer token |
| Browsers | Server · Caddy | 8443 | HTTPS | Open WebUI account |
| Server · LiteLLM, MCP | DGX Spark · vLLM | 8000 | HTTP | Bearer API key, plus a firewall rule on the source IP |
| Server · Prometheus | DGX Spark · GPU and machine exporters | 9835, 9100 | HTTP | None: only the firewall rule on the source IP protects them |
| Admins | Both machines | 22 | SSH | SSH keys |

All other ports are bound to localhost or to the internal Docker network. Server → Spark traffic stays on the local network, in plain HTTP; it can move to TLS if the security policy requires it.

## Components

| Component | Machine | Image / version | Role | Persistent data |
|---|---|---|---|---|
| Caddy | Server | `caddy:2.10.2` | TLS termination, routing, internal CA | certificates |
| LiteLLM | Server | `litellm:v1.98.1` | API gateway, per-user keys, quotas, routing | in Postgres |
| PostgreSQL | Server | `postgres:16-alpine` | LiteLLM's database | keys, usage |
| Open WebUI | Server | `open-webui:v0.11.4` | Web chat | accounts, conversations |
| MCP docs-internes | Server | in-house (Python) | Search tool for the standards, PDF/Word ingestion | source documents |
| Qdrant | Server | `qdrant:v1.19.2` | Vector index | embeddings |
| TEI ×2 | Server | `text-embeddings-inference:cpu-1.9` | Embeddings (bge-m3), reranking (bge-reranker-v2-m3) | model files |
| vLLM | Spark | vLLM 0.30 (arm64) | LLM inference | model weights, compilation cache |

## Security

- Two ports exposed on the server (443, 8443). From the server's IP, the Spark only accepts port 8000 (vLLM) and ports 9835 and 9100 (GPU and machine metrics read by Prometheus), plus SSH. In duo mode, Spark 2 opens only 9835 and 9100 to the server. The ufw rules are in `SERVEUR-ANNEXE.md`, section 4.
- One API key per user, with quotas and usage tracking. Revoking a key immediately cuts that person's access.
- The MCP server only offers read-only document search. No file or shell tool is reachable from the network.
- Secrets (master key, database password, tokens) are in a `.env` file with mode 600, never committed.

## Operations

- Runs fully offline (`HF_HUB_OFFLINE=1`). The Internet is only used to fetch images and model weights, which can also arrive on a transfer disk.
- All persistent data lives in a single data folder per machine: a backup is one folder.
- A model change is a profile in `config/modeles-spark/`. Clients keep the same model name.
- Monitoring: Prometheus on the server (port 9090, localhost) collects metrics from vLLM and the Sparks' exporters. The control panel (port 7000, localhost or SSH tunnel) also runs on the server, with a check script.

## Scaling inference

| Stage | Network | What it allows |
|---|---|---|
| **1 Spark** | none | One model up to ~100 GB, 8 simultaneous requests |
| **2 Sparks** | direct QSFP cable, 200 Gb/s | Either one model split across both (vLLM + Ray, tensor parallel 2, NCCL over RoCE), or two replicas balanced by LiteLLM |
| **4 Sparks** | 200 GbE switch (RoCE) | A larger split model, or 2 to 4 replicas behind LiteLLM |

The application server, the access points and the client configuration stay the same at every stage: only LiteLLM's list of inference backends changes.

## Differences from the current stack

| | Today ([vue-ensemble.md](vue-ensemble.md)) | Target (this page) |
|---|---|---|
| Application services | On Spark 1, next to vLLM | On a dedicated x86 server |
| Embeddings and reranker | vLLM in pooling mode, on the Spark's GPU | TEI on the server's CPU |
| Model | Split across two Sparks (duo) | One Spark, then 2 or 4 per the table above |
| GPU memory for vLLM | `VLLM_GPU_UTIL` 0.68 in duo, 0.74 on one Spark | ≈ 0.85, the Spark only runs the model |
| Configuration | `docker-compose.spark.yml` + `docker-compose.spark-duo.yml` | `docker-compose.serveur.yml` (untested) |
