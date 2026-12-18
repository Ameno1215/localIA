# Architecture

Diagrams and explanations of what runs, where, and how the building blocks talk to each other. When the stack changes, update the diagram in the same PR.

| Page | Content | Up to date as of |
|---|---|---|
| [vue-ensemble.md](vue-ensemble.md) | The duo stack on two DGX Sparks: machines, services, the path of a request, the annex server lead | 2026-11-16 |
| [cible-serveur-annexe.md](cible-serveur-annexe.md) | **Target architecture**: x86 application server + DGX Spark dedicated to the model. Network flows, components, security, scaling. Formatted version: [plateforme-cible.html](plateforme-cible.html) | 2026-11-16 |
| [agent-opencode.md](agent-opencode.md) | How the OpenCode coding agent works with our model: agent loop, tool calls, file selection, context sent, vLLM parsers, context limits and compaction | 2026-11-20 |
| [rag.md](rag.md) | RAG components and pipeline: off-the-shelf blocks, what our code adds, ingestion, retrieval, reranking, citations, benchmark | 2026-12-18 |

Page ideas to come: observability (logs, Prometheus, what we measure), the move to 4 Sparks.
