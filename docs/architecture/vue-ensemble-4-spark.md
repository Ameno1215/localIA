# Vue d'ensemble cible : le banc d'essai à 4 DGX Spark

> **Date** : 2026-12-04 · **Statut** : architecture **cible**, pas encore déployée. Aujourd'hui, deux Spark tournent en duo : voir [vue-ensemble.md](vue-ensemble.md).

## En une phrase

Quatre DGX Spark servent plusieurs modèles de langage, derrière une passerelle unique (LiteLLM) hébergée sur un serveur x86. Cette installation sert aussi de **banc d'essai** : on y compare des modèles et des répartitions sur les 4 machines, avec un benchmark construit sur nos propres données (logiciel de carte à puce).

## Ce qui relève des essais et ce qui est de l'outillage

| Partie | Nature | Rôle dans les travaux |
|---|---|---|
| Configurations de modèles sur les 4 Spark (familles A à D, ci-dessous) | **Objet des essais** | Ce qu'on mesure et compare |
| Benchmarks : publics, charge, benchmark maison sur nos données | **Méthode d'essai** | [Processus en 4 étapes](../processus/benchmark-modeles.md), [plan de tests de charge](../processus/plan-tests-charge.md), [plan d'évaluation](../../PLAN-EVALUATION.md) |
| Routage des requêtes selon la difficulté et la charge (#17, #18) | **Piste d'étude** | À concevoir et mesurer sur ce banc |
| Caddy, LiteLLM, Open WebUI, Postgres, Qdrant, Prometheus | Outillage (logiciels existants) | Faire tourner le banc et collecter les mesures |

## Machines et services (configuration de référence B)

La configuration de référence suit le plan de tests de charge : un gros modèle d'agent de code sur deux Spark, un petit modèle rapide, un modèle de vision qui porte aussi le RAG.

```mermaid
flowchart LR
    subgraph postes["Postes de l'équipe (~30 développeurs)"]
        nav["Navigateur"]
        oc["OpenCode<br/>(agent de code)"]
    end

    subgraph srv["Serveur applicatif x86 (sans GPU)"]
        caddy["Caddy<br/>HTTPS 443 / 8443"]
        owui["Open WebUI"]
        litellm["LiteLLM<br/>clés, quotas,<br/>routage par rôle"]
        router["Routeur auto<br/>difficulté + charge<br/>(#17, #18, à étudier)"]
        pg[("Postgres")]
        mcp["MCP docs<br/>recherche dans les normes"]
        qdrant[("Qdrant")]
        prom["Prometheus<br/>+ résultats des benchmarks"]
    end

    subgraph paire["Spark 1 + Spark 2 · rôle code-agent"]
        s1["vLLM tête<br/>gros modèle, 1/2"]
        s2["vLLM worker<br/>gros modèle, 1/2"]
    end

    subgraph s3b["Spark 3 · rôle fast"]
        s3["vLLM<br/>petit modèle rapide"]
    end

    subgraph s4b["Spark 4 · rôle vision + RAG"]
        s4["vLLM<br/>modèle de vision"]
        emb["Embeddings<br/>+ reranker"]
    end

    nav -->|HTTPS| caddy
    oc -->|HTTPS| caddy
    caddy --> owui
    caddy --> litellm
    caddy --> mcp
    owui --> litellm
    litellm --> pg
    litellm -.-> router
    litellm -->|code-agent| s1
    litellm -->|fast| s3
    litellm -->|vision| s4
    s1 <==>|"câble QSFP<br/>NCCL en RDMA, TP=2"| s2
    mcp --> qdrant
    mcp --> emb
    prom -.->|métriques| s1
    prom -.-> s2
    prom -.-> s3
    prom -.-> s4
```

| Machine | Rôle | Ce qui y tourne |
|---|---|---|
| Spark 1 + Spark 2 | `code-agent` | Le modèle le plus capable, coupé en deux (parallélisme tensoriel sur le câble QSFP, RoCE) : poids et cache KV moitié sur chaque Spark |
| Spark 3 | `fast` | Un petit modèle rapide (MoE à peu de paramètres actifs) pour les requêtes simples et en repli quand le gros modèle sature |
| Spark 4 | `vision` + RAG | Un modèle qui lit les images (transcription des tableaux et schémas des normes), plus les embeddings et le reranker de la recherche documentaire |
| Serveur x86 | Accès et données | Tout ce qui n'est pas un modèle : la mémoire des Spark reste au modèle et au cache KV (voir [cible-serveur-annexe.md](cible-serveur-annexe.md)) |

## Les configurations comparées sur le banc

Le choix final n'est pas fait : il dépend des mesures. Quatre familles de répartition sont comparées ([détail](../processus/benchmark-modeles.md#les-familles-de-configurations)).

```mermaid
flowchart TB
    subgraph A["A · Un gros modèle sur 4 Spark"]
        a1["Spark 1"] === a2["Spark 2"] === a3["Spark 3"] === a4["Spark 4"]
    end
    subgraph B["B · Référence : gros en duo + 2 petits"]
        b1["Spark 1"] === b2["Spark 2"]
        b3["Spark 3<br/>fast"]
        b4["Spark 4<br/>vision + RAG"]
    end
    subgraph C["C · Moyen-gros sur 3 + 1 petit"]
        c1["Spark 1"] === c2["Spark 2"] === c3["Spark 3"]
        c4["Spark 4<br/>petit"]
    end
    subgraph D["D · Deux duos"]
        d1["Spark 1"] === d2["Spark 2"]
        d3["Spark 3"] === d4["Spark 4"]
    end
```

`===` : un même modèle réparti sur ces Spark. La famille A demande un câblage des 4 Spark (commutateur ou maillage) ; B et D n'utilisent que des paires reliées en direct.

| Famille | Ce qu'elle permet de vérifier |
|---|---|
| A | Le gain de qualité d'un très gros modèle vaut-il une file d'attente unique et un débit limité par les liaisons entre 4 machines ? |
| B | Un gros modèle plus deux petits, avec un routage, sert-il mieux 30 développeurs qu'un seul gros ? |
| C | Compromis entre A et B |
| D | Deux modèles moyens en parallèle doublent-ils la capacité sans perte de qualité gênante ? |

## La boucle de mesure

Chaque configuration passe par les mêmes étapes, et chaque résultat est rattaché au modèle et à la configuration qui l'ont produit.

```mermaid
flowchart LR
    cfg["Configuration<br/>(modèles + répartition)"] --> pub["Étape 2<br/>benchmarks publics<br/>mesuré vs publié"]
    pub --> charge["Étape 3<br/>tests de charge<br/>objectifs de service"]
    charge --> maison["Étape 4<br/>benchmark maison<br/>sur nos données"]
    maison --> res[("Résultats<br/>+ métriques")]
    res --> dec["Décision<br/>docs/decisions/"]
    res -.->|"écart inexpliqué"| hyp["Nouvelle hypothèse<br/>et nouvel essai"]
    hyp -.-> cfg
```

Le benchmark maison porte sur nos tâches réelles de développement de cartes à puce : résoudre des bugs connus, expliquer du code, extraire les exigences testables d'une norme, détecter un écart entre une spécification et le code. Ce domaine est une niche : le composant a très peu de ressources (quelques kilo-octets de RAM, pas d'allocation dynamique) et le code doit résister aux attaques, sous certification sécuritaire. Ce code n'est pas public, donc les benchmarks génériques ne disent pas comment les modèles s'y comportent.

## Questions ouvertes

- Câblage des 4 Spark : deux paires en direct (B, D) ou commutateur pour la famille A.
- Routage : règles simples dans LiteLLM, routeur dédié, ou classement par le petit modèle (#18) ; prise en compte de la charge (#17) sans perdre le cache de préfixe d'une session d'agent.
- Le serveur applicatif x86 n'a pas encore été testé ([PR #27](https://github.com/Ameno1215/localIA/pull/27)).
