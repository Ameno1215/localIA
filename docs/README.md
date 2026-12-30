# Working documentation

This is where we take notes, write down reflections, explain how the platform works and draw its architecture. Everything is Markdown, and diagrams are [Mermaid](https://mermaid.js.org/): GitHub renders them directly, and they stay text that you edit like the rest.

Installation and usage guides stay at the root of the repository ([GUIDE.md](../GUIDE.md), [SPARK-DUO.md](../SPARK-DUO.md)…). This folder is for **thinking about** the platform, not for running it.

> ⚠ Do not confuse it with `docs-internes/`: that folder holds the **standards indexed by the RAG**. Nothing here is indexed there.

## What goes where

| Folder | Purpose | Example |
|---|---|---|
| [architecture/](architecture/) | Diagrams and explanations of what runs and how it talks | [Stack overview](architecture/vue-ensemble.md), [target architecture](architecture/cible-serveur-annexe.md) |
| [notes/](notes/) | Dated running notes: trials, measurements, observations | `2026-11-16-essai-qwen-duo.md` |
| [reflexions/](reflexions/) | Ideas and leads we are digging into, not yet settled | `routage-auto-par-difficulte.md` |
| [decisions/](decisions/) | Settled choices, with the reason (one numbered page per decision) | [0001: docs live in the repository](decisions/0001-doc-dans-le-depot.md) |
| [processus/](processus/) | How we do what recurs: steps, order, deliverables | [Model benchmark and ranking](processus/benchmark-modeles.md) |

A reflection that reaches a conclusion becomes a decision; a decision that changes the stack updates a diagram in `architecture/`.

> File names are kept in French so that existing links keep working; page content is in English.

## Adding a page

1. Copy [_modele.md](_modele.md) into the right folder.
2. Name the file in lowercase with hyphens. For a note, start with the date: `YYYY-MM-DD-topic.md`. For a decision, with the next number: `0002-topic.md`.
3. Add a line to the folder's `README.md`.

You can write directly from GitHub ("Add file" then "Create new file" in the folder), or in your editor and then commit.

## Mermaid diagrams in two minutes

A code block marked `mermaid` becomes a diagram:

````markdown
```mermaid
flowchart LR
    poste[Workstation] -->|HTTPS| caddy[Caddy]
    caddy --> litellm[LiteLLM]
```
````

```mermaid
flowchart LR
    poste[Workstation] -->|HTTPS| caddy[Caddy]
    caddy --> litellm[LiteLLM]
```

The most useful types here:

| Need | Mermaid type |
|---|---|
| Who talks to whom (services, machines) | `flowchart LR` with one `subgraph` per machine |
| How a request unfolds over time | `sequenceDiagram` |
| States of a service (stopped, starting, ready…) | `stateDiagram-v2` |
| Schedule, milestones | `gantt` |

To try a diagram before committing it: [mermaid.live](https://mermaid.live). If a label contains parentheses or colons, put it in quotes: `a["vLLM (Ray head)"]`.
