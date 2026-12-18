# Le RAG en détail

> **Date** : 2026-12-18 · **Auteur** : Antonin (rédigé avec Claude) · **Statut** : à jour (branche `spark-duo`)

## En une phrase

Le RAG n'est pas codé de zéro : il assemble des briques existantes (Qdrant, bge-m3, bge-reranker-v2-m3, TEI ou vLLM, LiteLLM, Open WebUI, MCP) autour d'environ 700 lignes de code maison : ingestion, outil de recherche, citations cliquables, journal et banc d'essai.

## Briques existantes

| Rôle | Brique | Où |
|---|---|---|
| Base vectorielle | Qdrant (pas pgvector : Postgres ne sert qu'à LiteLLM) | `docker-compose*.yml` |
| Embeddings | bge-m3 | TEI sur CPU (x86), vLLM mode pooling sur GPU (Spark ARM, où TEI n'existe pas) |
| Reranker | bge-reranker-v2-m3 | idem |
| Passerelle | LiteLLM (modèles `qwen-local`, `bge-m3`) | `config/litellm.yaml` |
| Interface | Open WebUI (a aussi son RAG intégré, même Qdrant et même bge-m3) | `docker-compose.yml` |
| Protocole d'outil | MCP : le LLM appelle l'outil `rechercher_docs` de lui-même | `services/mcp-docs/server.py` |

## Ce qu'on a écrit ou configuré

- **Ingestion** (`services/mcp-docs/ingest.py`) : PDF, DOCX, MD, TXT. Les tableaux Word deviennent des tableaux Markdown, l'en-tête est répété dans chaque morceau. Les images, schémas et pages scannées sont transcrits par le LLM s'il lit les images, puis indexés comme du texte. Indexation incrémentale ; un numéro de version force la réindexation quand l'extraction change.
- **Outil de recherche** (`server.py`, `rechercher_docs`) : sa description est générée à partir des fichiers réellement présents ; il sert aussi les PDF et les extraits de page.
- **Citations** : le modèle doit écrire une référence courte `[a1b2c3d4]` après chaque phrase appuyée sur un extrait. Le filtre `services/open-webui/filtre_sources.py` les transforme en liens numérotés qui ouvrent le PDF à la bonne page, vérifie qu'elles existent (une référence inventée devient « réf. inconnue ») et ajoute une section **Sources**.
- **Journal RAG** (`journal.py`) : durées (embedding, Qdrant, rerank), scores et passages retenus par recherche, pour comparer modèles et versions d'index.
- **Banc d'essai** (`bench/rag.py`, `bench/donnees/questions_rag.jsonl`) : 28 questions en français sur la GlobalPlatform Card Specification v2.3.1 (publique). Rappel@5 : 93 % avec reranker, 82 % sans. Mesures de latence (embeddings, rerank, Qdrant). Test public BEIR : `services/bench-public/rag_beir.py`.
- **Déploiement** : `docker-compose.serveur.yml` (serveur annexe, PR #27, non testé sur matériel) prévoit de déplacer embeddings et reranker sur le CPU du serveur, pour libérer le GPU des Spark et réduire la latence du rerank (p95 trop élevé lors des campagnes NO-GO).

## Fonctionnement de bout en bout

```mermaid
flowchart TD
  subgraph ingestion["Ingestion (une fois)"]
    D["docs-internes : PDF / DOCX / MD"] --> X["Extraction : texte, tableaux,<br/>images transcrites par le LLM"]
    X --> C["Morceaux ~1200 caractères,<br/>chevauchement 200"]
    C --> E1["bge-m3 : embeddings"]
    E1 --> Q[("Qdrant")]
  end
  subgraph question["À chaque question"]
    U["Utilisateur<br/>(Open WebUI ou OpenCode)"] --> L["Le LLM décide d'appeler<br/>rechercher_docs"]
    L --> E2["bge-m3 : vecteur de la question"]
    E2 --> S["Qdrant : 20 morceaux les plus proches"]
    S --> R["Reranker : relit les 20,<br/>garde les 5 meilleurs"]
    R --> P["5 extraits + références + liens<br/>renvoyés au LLM"]
    P --> A["Le LLM répond en citant [réf]"]
    A --> F["Filtre : réf → liens numérotés<br/>vers la page du PDF + Sources"]
  end
  Q -.-> S
```

1. **Découpage** : morceaux d'environ 300 tokens (1200 caractères, 200 de chevauchement), en respectant les paragraphes ; chacun garde son fichier et sa page.
2. **Embedding et stockage** : chaque morceau devient un vecteur dans Qdrant. L'identifiant est stable (`fichier#numéro`), donc la réindexation écrase au lieu de dupliquer.
3. **Recherche** : la question est vectorisée, Qdrant renvoie les 20 morceaux les plus proches (rapide, approximatif).
4. **Reranking** : le reranker lit la question avec chaque candidat et garde les 5 meilleurs. C'est lui qui fait passer le rappel@5 de 82 % à 93 %.
5. **Prompt** : le LLM reçoit les extraits avec leurs références et la consigne de citer sans rien inventer. Il n'appelle l'outil que si la question porte sur les documents.
6. **Citations** : le filtre Open WebUI remplace les références par des liens vérifiés. Dans OpenCode (sans filtre), le modèle écrit lui-même la section Sources.

## Fichiers

`services/mcp-docs/{ingest,server,journal}.py` · `services/open-webui/filtre_sources.py` · `docker-compose.yml`, `docker-compose.spark.yml`, `docker-compose.serveur.yml` · `config/litellm.yaml` · `bench/rag.py` · `services/bench-public/rag_beir.py`

## Ce qu'on en retient

- Briques standard, valeur ajoutée dans l'ingestion (tableaux, images), les citations vérifiées et la mesure.
- À suivre : déplacement du reranker sur le serveur annexe (#27), amélioration du rappel@5, et la page observabilité (journal RAG).

Chiffres issus des notes de campagne (`docs/notes/2026-12-14-reference-duo.md`), non remesurés pour cette page.
