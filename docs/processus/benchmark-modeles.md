# Processus de benchmark et de classement des modèles

> **Date** : 2026-11-17, mis à jour le 2026-12-11 · **Auteur** : Antonin · **Statut** : en cours (étape 2 en cours sur le duo, étapes 3 et 4 à reprendre ensuite)

## Contexte

À terme, la plateforme tournera sur **4 DGX Spark reliés entre eux** (4 × 128 Go de mémoire unifiée), qui ne feront tourner que les modèles. Il faut décider comment les occuper :

- **un gros modèle réparti sur les 4 Spark**, le plus capable possible, que tout le monde se partage ;
- ou **un modèle un peu moins gros** (sur 2 ou 3 Spark) **plus un ou deux petits modèles rapides** sur les Spark restants, pour les questions simples, l'autocomplétion ou absorber la charge.

Pour trancher, on note chaque **modèle** et chaque **configuration** (répartition sur les Spark, quantification, options vLLM) avec le même processus, en quatre étapes. **Le processus est le même pour 1, 2 ou 4 Spark et pour n'importe quelle combinaison de modèles** : seuls les profils changent. Le but n'est pas seulement la qualité des réponses, mais aussi de **tenir la charge de nombreux utilisateurs simultanés**.

L'ordre compte. Une configuration qui produit des erreurs, des délais dépassés ou des réponses tronquées fausse tous les scores mesurés ensuite. On commence donc par **trouver la configuration qui tient la charge sans erreur**, puis on vérifie qu'elle donne **les performances annoncées**, et seulement ensuite on la note **sur nos propres données**.

Le détail technique des mesures (jeux, notation, scripts) est dans [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) pour les benchmarks publics et le benchmark maison, et dans le [README de la suite `bench/`](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md) ([PR #23](https://github.com/Ameno1215/localIA/pull/23)) pour les tests de charge. Cette page explique l'enchaînement et ce que chaque étape doit produire.

## Vue d'ensemble

```mermaid
flowchart TD
    nouveau(["Nouveau modèle publié,<br/>nouvelle image vLLM,<br/>nouveau matériel"]) --> e1

    subgraph e1["Étape 1 · Inventaire et première analyse"]
        e1a["Lister modèles et configurations<br/>qui tiennent sur 1, 2, 3 ou 4 Spark"]
        e1b["Relever les benchmarks publiés<br/>(fiches, recettes NVIDIA, classements)"]
        e1a --> e1b
    end

    subgraph e2["Étape 2 · Tests de charge (phases 0 à 7)"]
        e2a["python3 -m bench campagne<br/>réseau, capacité, charge mixte, RAG,<br/>endurance, pannes, limites"]
        e2b{"Go / no-go :<br/>zéro erreur, objectifs<br/>de service tenus ?"}
        e2a --> e2b
    end

    subgraph e3["Étape 3 · Vérification avec les benchmarks publics"]
        e3a["scripts/bench-public.py<br/>sur la configuration retenue"]
        e3b{"Chiffres mesurés<br/>≈ chiffres publiés ?"}
        e3a --> e3b
    end

    subgraph e4["Étape 4 · Benchmark maison"]
        e4a["Nos données : carte à puce,<br/>embarqué sécurisé, tickets internes,<br/>questions-réponses, RAG sur nos normes"]
    end

    e1 -->|"liste courte<br/>5 à 8 modèles"| e2
    e2b -->|"non"| regl["Régler vLLM, LiteLLM, réseau<br/>(KV, MAX_SEQS, limites par clé)"]
    regl --> e2a
    e2b -->|"oui : réglages figés"| e3
    e3b -->|"non : profil mal réglé ?"| corr["Corriger le profil<br/>(parser, quantification,<br/>raisonnement, max-tokens)"]
    corr --> e3a
    e3b -->|oui| e4
    e4 --> classement["Classement final<br/>qualité métier × capacité"]
    classement --> adr["Décision écrite<br/>docs/decisions/"]
```

| Étape | Question | Coût | Ce qui sort |
|---|---|---|---|
| 1. Inventaire | Qu'est-ce qui tient sur nos Spark, et que disent les chiffres publiés ? | Lecture, quelques heures | [Tableau des candidats](candidats-modeles.md), liste courte |
| 2. Charge | Avec quels réglages la configuration tourne-t-elle sans erreur, et combien d'utilisateurs tient-elle ? | ~1 h (essai rapide) à ~15 h (campagne complète) par configuration, plus les réglages | Réglages figés, nombre d'utilisateurs tenus, go / no-go |
| 3. Benchmarks publics | Retrouve-t-on les chiffres publiés avec ces réglages ? | 1 à 3 h par modèle (rapide), une nuit (complet) | Couples modèle × configuration validés, écarts expliqués |
| 4. Benchmark maison | Lequel est le meilleur sur notre métier ? | Construction du jeu : plusieurs jours-ingénieur ; exécution : une nuit par finaliste | Score par usage, finalistes départagés |

Les étapes 2 et 3 ne demandent rien à l'équipe en dehors du temps machine. L'étape 4 demande d'écrire les cas : **on construit son jeu dès maintenant, en parallèle des étapes 2 et 3**, sinon il sera le goulot d'étranglement. Il en va de même pour les questions RAG de la phase 3 et les tickets de la phase 7.

```mermaid
flowchart LR
    a["Étape 1<br/>15 à 25 modèles<br/>et variantes"] --> b["Étape 2<br/>5 à 8 modèles,<br/>3 ou 4 configurations"]
    b --> c["Étape 3<br/>configurations<br/>qui tiennent la charge"]
    c --> d["Étape 4<br/>2 ou 3 finalistes"]
    d --> e["1 configuration<br/>retenue"]
```

Les nombres sont des ordres de grandeur : l'important est que chaque étape réduise la liste avant la suivante. L'essai rapide de l'étape 2 (`campagne --rapide`, ~1 h) suffit à écarter un candidat qui plante ou qui est bien trop lent, avant d'y passer une campagne complète.

## Étape 1 : lister les modèles et les configurations

### Le budget matériel

| | Par Spark | 4 Spark |
|---|---|---|
| Mémoire unifiée | 128 Go | 512 Go |
| Réservable par vLLM sur le Spark qui porte aussi la pile (Open WebUI, RAG, LiteLLM…) | ~86 à 92 Go (mesuré en duo, `VLLM_GPU_UTIL` 0.68 à 0.74) | |
| Réservable sur un Spark qui ne fait que du vLLM | ~110 Go | |

Quand la pile part sur une autre machine (le PC de Luiza, puis le futur hyperviseur ; voir le serveur annexe, [PR #27](https://github.com/Ameno1215/localIA/pull/27)), le Spark 1 retrouve lui aussi ~110 Go. À garder en tête : cela change ce qui tient sur 4 Spark.

Un modèle doit laisser de la place au **cache KV** (le contexte des utilisateurs en cours) : un modèle qui tient tout juste ne sert qu'un ou deux utilisateurs à la fois. Règle de départ : poids ≤ 70 % de la mémoire réservée.

### Les familles de configurations

```mermaid
flowchart TB
    subgraph A["A · Un gros modèle sur 4 Spark"]
        direction LR
        a1["Spark 1<br/>G, 1/4"] === a2["Spark 2<br/>G, 1/4"] === a3["Spark 3<br/>G, 1/4"] === a4["Spark 4<br/>G, 1/4"]
    end

    subgraph B["B · Un moyen sur 2 Spark + un ou deux petits"]
        direction LR
        b1["Spark 1<br/>M, 1/2"] === b2["Spark 2<br/>M, 1/2"]
        b2 ~~~ b3["Spark 3<br/>petit P1"] ~~~ b4["Spark 4<br/>petit P2<br/>ou réplique de P1"]
    end

    subgraph C["C · Un moyen plus sur 3 Spark + un petit"]
        direction LR
        c1["Spark 1<br/>M+, 1/3"] === c2["Spark 2<br/>M+, 1/3"] === c3["Spark 3<br/>M+, 1/3"]
        c3 ~~~ c4["Spark 4<br/>petit P"]
    end

    subgraph D["D · Deux duos"]
        direction LR
        d1["Spark 1<br/>M1, 1/2"] === d2["Spark 2<br/>M1, 1/2"]
        d2 ~~~ d3["Spark 3<br/>M2, 1/2"] === d4["Spark 4<br/>M2, 1/2"]
    end

    A ~~~ B ~~~ C ~~~ D
```

Un trait double relie les Spark qui se partagent un même modèle. G : gros modèle (300 à 400 Go de poids) ; M : modèle moyen ; P : petit modèle rapide ; pour D, M1 et M2 sont deux modèles différents ou deux répliques du même.

| Famille | Pour | Contre | À vérifier |
|---|---|---|---|
| **A** : 1 gros sur 4 | Qualité maximale, un seul modèle à maintenir | Tous les utilisateurs dans la même file ; débit par requête limité par les liaisons entre Spark ; si un Spark tombe, plus de modèle | Câblage des 4 Spark (switch ou maillage), TP=4 ou TP=2 × PP=2 |
| **B** : moyen sur 2 + 1 ou 2 petits | Les questions simples ne bloquent pas les longues sessions OpenCode ; panne d'un Spark = service dégradé, pas coupé | Il faut router les requêtes (issues #17 et #18) ; le moyen est moins capable que le gros | Qualité du routage, part du trafic que le petit absorbe |
| **C** : moyen sur 3 + 1 petit | Plus de mémoire pour un modèle « moyen plus » ou pour son cache KV | TP=3 est rarement possible (le nombre de têtes doit être divisible) : passe par du pipeline parallel, plus lent | Que vLLM accepte la répartition sur 3 |
| **D** : deux duos | Redondance complète ou deux spécialités (code / documentation) | Deux modèles moyens au lieu d'un gros | Si deux spécialités valent mieux qu'un généraliste plus gros |

Chaque famille se décline ensuite en **variantes** : quantification (NVFP4, FP8), décodage spéculatif ou non, raisonnement activé ou non, contexte maximal. Une variante = un profil `config/modeles-spark/*.env`.

### Relever les benchmarks publiés

Pour chaque candidat, une ligne dans le [tableau des candidats](candidats-modeles.md) avec :

- taille totale et active, quantification, poids sur disque, **nombre minimal de Spark** ;
- existence d'une recette vLLM pour le DGX Spark (NVIDIA, recipes.vllm.ai, communautaire) et image nécessaire ;
- contexte maximal, appel d'outils (parser), raisonnement, vision ;
- licence ;
- débit publié (tok/s pour 1 requête sur Spark, s'il existe) ;
- **benchmarks publiés**, en priorité ceux que l'étape 3 sait refaire : MMLU-Pro, GPQA Diamond, IFEval, HumanEval+ / MBPP+, Aider polyglot, RULER, LongBench v2. On note aussi ceux qu'on ne refait pas mais qui comptent pour nous (SWE-bench Verified, LiveCodeBench, TerminalBench), sans les mettre au même niveau.

Pour chaque chiffre, on note **la source, la date et les conditions** : précision (BF16 ou quantifié), raisonnement activé ou non, budget de jetons, nombre d'essais. Sans les conditions, un chiffre publié ne sert à rien à l'étape 3. Un chiffre fourni seulement par l'éditeur et jamais reproduit est marqué « non vérifié ».

### Critères d'élimination

Un candidat sort de la liste s'il :

- ne tient sur aucune configuration avec au moins ~20 % de mémoire pour le cache KV ;
- n'a pas d'image vLLM qui tourne sur ARM64 / GB10 ;
- n'appelle pas d'outils de façon fiable (indispensable pour OpenCode et le RAG par MCP) ;
- a une licence incompatible avec un usage en entreprise ;
- est nettement en dessous des autres de sa taille sur les benchmarks de code et d'agent publiés.

**Livrable** : le tableau rempli, et une liste courte de 5 à 8 modèles pour l'étape 2 (charge), avec au moins un candidat par rôle (gros, moyen, petit).

## Étape 2 : trouver la configuration qui tient la charge sans erreur

But : savoir avec quels **réglages** une configuration tourne **sans erreur**, **combien d'utilisateurs simultanés** elle tient, et si elle est prête à être ouverte à toute l'équipe. C'est ici que les familles A, B, C et D se comparent vraiment : un modèle plus capable qui ne tient que 3 utilisateurs n'est pas le bon choix. Les réglages trouvés ici sont **figés** et servent tels quels aux étapes 3 et 4.

Le plan d'origine est le **[plan de tests de charge et de limites](plan-tests-charge.md)** (Tim, 2026-11-09). Il est automatisé par la suite `bench/` ([PR #23](https://github.com/Ameno1215/localIA/pull/23), branche `bench-tests-charge`, pas encore fusionnée dans `spark-duo`), qui ajoute une phase 7. Le mode d'emploi complet est dans son [README](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md).

### Ce qui limite en premier

Avec une trentaine d'utilisateurs d'OpenCode, la première limite n'est presque jamais le débit en jetons par seconde. Dans l'ordre :

1. **La réserve de cache KV** : sessions simultanées ≈ réserve KV (jetons) ÷ contexte moyen par session. Sur le duo, la réserve est fixée à 12 Gio par Spark (~959 k jetons) : au-delà, vLLM met des requêtes en attente ou les préempte.
2. **La vitesse par utilisateur** quand ils sont nombreux : le débit total monte, mais chacun reçoit moins de jetons par seconde.
3. **La température** sur les longues exécutions (bridage, voire coupure d'un Spark).
4. **L'équité** : l'essaim d'agents d'un seul développeur qui affame les autres.

On surveille donc des indicateurs par couche (usage KV, préemptions, requêtes en attente, TTFT, ITL, `MemAvailable`, fréquence, pertes RoCE, surcoût LiteLLM…), pas l'utilisation GPU, qui est proche de 100 % sur un serveur en bonne santé. Le tableau complet est dans le [plan](plan-tests-charge.md#les-limites-couche-par-couche).

### Objectifs de service proposés

| Mesure (p95) | Cible |
|---|---|
| Premier jeton, tour suivant (préfixe en cache) | < 3 s |
| Premier jeton, prompt froid de 64 k jetons | < 45 s |
| Vitesse de génération par requête | ≥ 20 tok/s sur le modèle d'agent, ≥ 50 tok/s sur le modèle rapide |
| Latence entre jetons p99 | < 150 ms |
| Taux d'erreur | < 0,5 % |
| Attente en file | ≈ 0 la plupart de la journée |

Hypothèse : 10 à 15 sessions d'agent actives un jour normal, plus de 30 aux pics. Ces cibles sont à ajuster après une semaine d'usage réel ; elles répondent à la décision 5 de PLAN-EVALUATION.

### Les phases

```mermaid
flowchart LR
    p0["0 · Réseau<br/>NCCL, RoCE"] --> p1["1 · Capacité<br/>4K / 32K / 64K"]
    p1 --> p2["2 · Charge mixte<br/>10 → 45 devs"]
    p2 --> p3["3 · RAG"]
    p3 --> p4["4 · Endurance<br/>8 h"]
    p4 --> p5["5 · Pannes"]
    p5 --> p6["6 · Limites"]
    p6 --> go{"Go / no-go"}
    go -.-> p7["7 · Qualité<br/>avec OpenCode"]
```

| Phase | Commande | Durée | Ce qu'elle fait | Ce qui doit passer |
|---|---|---|---|---|
| 0. Réseau | `./bench/reseau.sh` | ½ j | Pile arrêtée : `ib_write_bw` entre chaque paire de Spark, NCCL `all_reduce_perf` sur 3 essais, compteurs de pertes RoCE, vérification que NCCL passe bien en RDMA et pas en TCP | NCCL stable à 5 % près et au-dessus du plancher du profil (10 Go/s ; ~20 Go/s attendus en duo), RDMA ≥ 80 Gb/s, zéro perte |
| 1. Capacité | `python3 -m bench capacite` | 1 j / modèle | Chaque modèle seul, en direct sur vLLM, nombre de clients croissant, prompts de 4K, 32K et 64K jetons, en mode `froid` (prompt unique, pire cas) et `prefixe` (historique fixe + 2K nouveaux jetons, comme une session OpenCode) | Le **genou** : le plus grand nombre de clients qui tient zéro erreur, la vitesse minimale du rôle et le TTFT cible |
| 2. Charge mixte | `python3 -m bench charge --creer-cles` | 1–2 j | Développeurs virtuels à travers LiteLLM, une clé chacun, sessions d'agent de 10K à 80K jetons avec temps de réflexion, paliers 10 → 20 → 30 → 45 | À 30 développeurs : zéro préemption, erreurs < 0,5 %, TTFT et vitesse dans l'objectif, surcoût LiteLLM < 50 ms |
| 3. RAG | `python3 -m bench rag` (dans le conteneur `mcp-docs`) | ½ j | Latence des embeddings, du rerank sur 50 candidats et de Qdrant ; rappel@5 avec et sans reranker | Rerank p95 < 500 ms, recherche p95 < 200 ms, rappel@5 ≥ 85 % |
| 4. Endurance | `python3 -m bench charge --endurance 8 --devs 21` + sondes | 1 nuit | ~70 % du genou pendant 8 h, sondes de température et de fréquence lancées depuis une autre machine | Aucune coupure, fréquence ≥ 1 400 MHz, dérive de latence < 10 % par rapport à la 1re heure |
| 5. Pannes | `python3 -m bench pannes` | ½ j | Redémarre vLLM, le `ray-worker` du Spark 2, LiteLLM et Postgres ; mesure la gêne vue par les clients | Repli LiteLLM fonctionnel (s'il y a un modèle de repli), retour en moins de 10 min, aucune clé perdue |
| 6. Limites | `python3 -m bench limites` | ½ j | Prompt trop long, clé qui lance trop d'agents, requête sans `max_tokens`, appels d'outils mal formés | Erreurs propres (400, 429), les autres utilisateurs restent dans l'objectif |
| 7. Qualité | `python3 -m bench qualite [--vision]` | 2–3 j | OpenCode résout des tickets internes clos sur une copie du dépôt ; les tests et contrôles (pas de `malloc`, cppcheck…) jugent ; questions sur images | Hors go / no-go : c'est la première brique du benchmark maison (étape 4) |

`python3 -m bench campagne` enchaîne les phases 0 à 6 sans surveillance (~15 h, endurance comprise), puis affiche la grille [go / no-go](plan-tests-charge.md#go--no-go-avant-douvrir-aux-30-développeurs). `--rapide` fait un essai à blanc d'environ 1 h, `--phases 1-3,6` n'en joue qu'une partie. `python3 -m bench rapport` refait la grille à partir des derniers résultats. Les phases se font dans l'ordre : chacune élimine une cause d'erreur pour la suivante (un problème de latence en phase 2 ne peut plus venir d'un câble ou d'un Spark qui chauffe).

Quand une limite est atteinte, on corrige d'abord la cause que l'indicateur désigne (réglages vLLM, limites par clé LiteLLM, réseau, refroidissement) : la [table des réglages](plan-tests-charge.md#que-régler-quand-une-limite-est-atteinte) donne les premiers à essayer. Ajouter des Spark ou changer de modèle vient en dernier.

Pour les configurations à plusieurs modèles, le routage automatique ([issue #18](https://github.com/Ameno1215/localIA/issues/18)) et l'indicateur de charge par modèle ([issue #17](https://github.com/Ameno1215/localIA/issues/17)) sont testés pendant les phases 2 et 5.

### Conditions de mesure

Ce que les campagnes de décembre sur le duo ont appris :

- **Des machines propres** : redémarrer les Spark avant une campagne de référence, et vérifier qu'aucun autre client ne tourne. Un conteneur de benchmark oublié (21 novembre au 9 décembre) et une mémoire d'échange pleine après 44 jours sans redémarrage ont divisé le débit réseau par 7 et faussé toutes les mesures de la période.
- **Un démarrage de vLLM vérifié** : la vitesse à 1 client varie d'un démarrage à l'autre (~24 ou ~30 tok/s). Le protocole de référence commence par une sonde de 3 min (1 client, 32K) et relance vLLM jusqu'à deux fois si elle est lente (p95 < 28 tok/s).
- **Des paliers longs** : 10 min par palier (1, 4, 8, 16 clients) au lieu de 3, qui donnaient ±30 % d'écart.
- **Deux campagnes identiques** avant de figer une référence, pour connaître l'écart d'une exécution à l'autre.

La sonde de démarrage (`python3 -m bench demarrage`) et le protocole de référence (`campagne --protocole reference`) n'existent pour l'instant que sur le Spark 1 (branche locale `feat/bench-sonde-paliers-longs`), pas encore sur GitHub.

Limite connue de la phase 3 : le rappel@5 se mesure aujourd'hui sur **6 questions d'exemple** portant sur une norme fictive du dépôt. Le 67 % mesuré ne dit donc rien de nos vraies datasheets. Il faut une trentaine de vraies questions dont la réponse se trouve sur une page connue de nos normes : ce jeu est en préparation. La phase 3 tourne aussi seule, pas pendant la charge de la phase 2 ni pendant une ingestion, contrairement au plan.

### Où on en est (duo, Qwen3.8-Flash-Next NVFP4)

Le suivi détaillé est dans l'[issue #33](https://github.com/Ameno1215/localIA/issues/33). Dernière campagne de référence le 10 décembre, après réglages (cache KV fixé à 12 Gio par Spark, 16 requêtes simultanées) : zéro erreur, mais **no-go** (9 critères tenus, 5 non tenus). À 32K en cache : 0,8 s et 32 tok/s pour 1 client, 2,5 s et 16 tok/s chacun pour 8 clients. Moins de 10 développeurs réalistes tiennent l'objectif, le débit total plafonne vers 47 tok/s à partir de 20 développeurs, rerank p95 5,2 s. Les limites sont maintenant la vitesse par client et la taille du cache KV. Prochaines étapes : une deuxième campagne identique pour mesurer l'écart, puis le serveur annexe ([PR #27](https://github.com/Ameno1215/localIA/pull/27)) avec la même campagne.

### Le résultat

- Pour chaque configuration : son **genou** par modèle (sessions simultanées à 32K et 64K qui respectent l'objectif), ses réglages retenus, et le résultat de la grille go / no-go.
- Le résultat lisible reste une phrase : « **la configuration X tient N sessions d'agent actives en respectant l'objectif** ».
- Une configuration qui échoue au go / no-go après réglages sort de la liste, ou n'est gardée que pour un usage plus réduit (moins d'utilisateurs, petits modèles pour les tâches simples).

**Livrable** : une note de [docs/notes/](../notes/) par configuration (rapport de campagne, réglages figés, go / no-go).

## Étape 3 : vérifier les chiffres publiés avec les benchmarks publics

But : s'assurer que **notre installation** (quantification, image vLLM, parser d'outils, raisonnement, duo) donne bien les performances annoncées. Un écart important désigne presque toujours un profil mal réglé plutôt qu'un mauvais modèle. Cette étape ne classe pas encore les modèles sur notre métier.

Elle se fait **avec les réglages figés à l'étape 2**, sur des machines où rien d'autre ne tourne : sinon les délais dépassés et les réponses coupées passent pour de mauvais scores.

L'outil existe : `scripts/bench-public.py` (volet 1, PR #16, détaillé au § 2 de [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md)).

```bash
./scripts/bench-public.py preparer                                # une fois, avec Internet
./scripts/modeles.py utiliser <profil>                            # charger le candidat, réglages de l'étape 2
./scripts/bench-public.py lancer --note "étape 3" --sans charge   # préréglage rapide, 1 à 3 h
./scripts/bench-public.py lancer --preset complet --sans charge   # pour les modèles retenus, une nuit
./scripts/rapport-modeles.py                                      # tableau comparatif
```

La famille `charge` de `bench-public.py` (un `vllm bench serve` rapide) fait doublon avec l'étape 2 : on la saute (`--sans charge`).

### Comparer mesuré et publié

Pour chaque benchmark mesuré qui a un équivalent publié :

| Benchmark | Publié | Conditions publiées | Mesuré | Écart | Verdict |
|---|---|---|---|---|---|
| _ex. MMLU-Pro_ | _~85,5_ | _estimation, raisonnement_ | _85,6_ | _0_ | _validé_ |
| _ex. GPQA Diamond_ | _91,5 %_ | _NVFP4, raisonnement, 131k jetons, recette NVIDIA_ | _61_ | _−30_ | _diagnostic : réponses coupées à 16 384 jetons_ |

Les deux exemples viennent du premier passage complet sur le duo (Qwen3.8-Flash-Next NVFP4, 24 novembre).

```mermaid
flowchart TD
    m["Mesure du volet 1"] --> q{"Écart avec le chiffre publié"}
    q -->|"≤ 3 points"| ok["Validé :<br/>le profil passe à l'étape 4"]
    q -->|"3 à 8 points"| cond{"Conditions identiques ?<br/>(précision, raisonnement,<br/>budget, harnais)"}
    cond -->|non| ok2["Écart expliqué :<br/>noté, validé"]
    cond -->|oui| diag
    q -->|"> 8 points"| diag["Diagnostic"]
    diag --> d1["Réponses tronquées ?<br/>(tronquees_pct, --max-tokens)"]
    diag --> d2["Parser d'outils ou de raisonnement ?"]
    diag --> d3["Gabarit de chat, quantification,<br/>cache KV en fp8 ?"]
    d1 & d2 & d3 --> fix["Corriger le profil .env, relancer"]
    fix --> m
    diag -->|"écart qui persiste<br/>après correction"| out["Noté : le chiffre publié<br/>n'est pas reproductible chez nous"]
```

Les seuils (3 et 8 points) sont un point de départ, à ajuster quand on connaîtra la variabilité réelle : `rapport-modeles.py` donne l'écart-type dès deux exécutions, et un écart plus petit que cet écart-type n'est pas un écart.

À ne pas oublier :

- les jeux publics sont en anglais, surtout en Python, et certains ont été vus à l'entraînement : ils détectent un profil cassé, ils ne départagent pas deux bons modèles ;
- on compare aussi le **débit** mesuré à l'étape 2 (tok/s pour 1 client) au débit des recettes NVIDIA : un débit bien plus bas signale le plus souvent un décodage spéculatif inactif ou une image différente ;
- le budget de sortie (`--max-tokens`, 16 384 par défaut) doit être au niveau des conditions publiées : un modèle qui raisonne longtemps est coupé avant sa réponse, ce qui coûte des dizaines de points (GPQA, Aider) ;
- on teste chaque modèle **avec et sans raisonnement** (`--sans-raisonnement`) : c'est souvent là que le choix se joue entre qualité et latence.

**Livrable** : une note datée dans [docs/notes/](../notes/) par série de mesures (profils, écarts, corrections faites), et la liste des couples modèle × configuration validés.

## Étape 4 : benchmark maison sur nos cas d'usage terrain

But : départager les finalistes **sur notre métier**, la carte à puce et l'embarqué sécurisé, là où aucun benchmark public ne dit rien. C'est l'étape qui décide. Elle correspond au volet 2 de [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) (§ 3 et 4), qui donne les règles détaillées.

Deux morceaux existent déjà dans la suite de charge et se remplissent avec le même matériel :

- la **phase 7** (`python3 -m bench qualite`) fait résoudre des tickets par OpenCode et les juge par les tests. Elle n'a qu'un exemple (`tampon-circulaire`) : il faut 15 à 20 tickets clos de notre historique ;
- le **rappel@5 de la phase 3** a besoin d'une trentaine de vraies questions sur nos normes, avec le fichier et la page attendus. Ces questions servent aussi à noter le RAG ici.

### Les deux familles de cas

**Résolution de bugs connus** (§ 4.3 de PLAN-EVALUATION)

- **Vrais bugs historiques**, tirés du gestionnaire de tickets et de git : le symptôme (ticket, trace, test qui échoue) est donné au modèle, le commit de correction est la référence, les tests de non-régression jugent. Les plus représentatifs : débordements de buffer, alignement, endianness, gestion des états APDU, contre-mesures aux attaques en faute.
- **Bugs injectés** dans un module C bien testé (mutation : `<` ↔ `<=`, décalage de ±1, condition inversée, mauvais index). Beaucoup de cas sans effort humain, notés par exécution.
- On mesure : % de bugs corrigés, % de correctifs qui cassent un autre test, bonne localisation de la fonction fautive, taille du correctif.

**Questions-réponses** (§ 4.1 de PLAN-EVALUATION)

- Domaine : ISO 7816-3/4, ISO 14443, GlobalPlatform, Java Card, EMV, Critères Communs, contraintes mémoire et énergie d'une carte, sécurité du code embarqué.
- Trois formes : QCM (noté automatiquement), réponse courte avec faits attendus (regex, format de `evals/normes.jsonl`), problème ouvert avec grille de points attendus.
- 10 % de questions sans réponse ou à prémisse fausse : on attend un refus ou une correction, pas une invention.
- Sources : questions réellement posées en revue ou par un nouvel arrivant, erreurs déjà constatées chez les modèles.

### Construire le jeu

```mermaid
flowchart LR
    col["Collecter<br/>tickets, commits,<br/>questions réelles"] --> fmt["Mettre au format<br/>(JSONL, champ origine)"]
    fmt --> rel["Relecture<br/>par un 2e ingénieur"]
    rel --> gel["Geler une version<br/>(v1, v2…)"]
    gel --> run["Passer les finalistes<br/>(evaluer.py)"]
    run --> ana["Analyser les échecs"]
    ana -.->|"cas ambigu ou faux :<br/>corrigé dans la version suivante"| fmt
```

Règles qui comptent (détail au § 3 de PLAN-EVALUATION) :

- **Au moins 50 cas par famille**, idéalement 100 : en dessous, deux modèles proches ne se distinguent pas.
- Les cas tirés de notre code ou de nos documents sont **confidentiels** : ils vivent dans `WS_DIR/evals-internes/` sur le Spark, jamais dans git. Le dépôt ne garde que le format et des exemples.
- Une version gelée ne se modifie plus : on corrige dans la version suivante et on repasse les finalistes, sinon les scores ne sont plus comparables.
- La notation se fait en local : par exécution pour les bugs, par correspondance pour les QCM et faits attendus, et par un LLM juge local **calibré sur 30 à 50 notes humaines** seulement pour les problèmes ouverts.

C'est aussi ce jeu qui débloque l'[issue #12](https://github.com/Ameno1215/localIA/issues/12) (questions de référence réelles pour l'évaluation fixe par profil).

**Livrable** : un score par famille et par finaliste, avec intervalle de confiance, dans `rapport-modeles.py`.

## Classement final

L'étape 1 est **éliminatoire** : un candidat qui ne tient sur aucune configuration ne va pas plus loin. L'étape 2 aussi, en partie : une configuration qui n'arrive pas à tourner sans erreur sort. L'étape 3 sert de **contrôle** : un profil qui ne retrouve pas les chiffres publiés est corrigé avant d'être noté. Les étapes 2 et 4 donnent la **note**.

Grille proposée comme point de départ, à trancher :

| Critère | Vient de | Poids proposé |
|---|---|---|
| Qualité sur nos bugs | Étape 4 | 30 % |
| Qualité sur nos questions-réponses | Étape 4 | 25 % |
| Capacité : utilisateurs tenus avec l'objectif de service | Étape 2 | 25 % |
| Vitesse ressentie : tok/s et premier jeton à 1 utilisateur | Étape 2 | 10 % |
| Exploitation : stabilité, image officielle ou communautaire, licence, nombre de modèles à maintenir | Étapes 1 et 2 | 10 % |

Pour les configurations à plusieurs modèles (B, C, D), la qualité est celle **du système** : les requêtes passent par le routage, donc la note de l'étape 4 se mesure à travers LiteLLM avec le modèle « auto », pas modèle par modèle.

Entre deux finalistes trop proches, on termine par une **revue humaine à l'aveugle** : le mode Arena d'Open WebUI (deux réponses anonymes côte à côte, vote de l'équipe).

Le choix final s'écrit dans [docs/decisions/](../decisions/), avec le tableau des scores et le lien vers les notes de mesure.

## Quand refaire le processus

| Événement | On reprend à |
|---|---|
| Nouveau modèle publié qui tient sur nos Spark | Étape 1 (une ligne au tableau), puis étape 2 (essai rapide d'abord) s'il est prometteur |
| Nouvelle image vLLM, nouveaux réglages ou nouvelle quantification d'un modèle retenu | Étape 2 (campagne de référence), puis étape 3 (préréglage rapide) pour vérifier qu'il n'a pas régressé |
| Changement de matériel ou d'architecture (services sur le PC de Luiza puis l'hyperviseur, passage à 4 Spark avec le switch) | Étape 1 pour les configurations, puis étapes 2 et 3 |
| Nouvelle version du jeu maison | Étape 4 pour les finalistes en cours |

Le journal des profils (issue #7) et le rapport par profil (issue #11) gardent l'historique : chaque exécution est datée et rattachée à son installation, pour suivre l'évolution dans le temps.

## Ce qu'on en retient

- Quatre étapes : inventaire, **charge d'abord** (trouver les réglages qui tiennent sans erreur), **benchmarks publics ensuite** (vérifier qu'on obtient les performances annoncées avec ces réglages), **benchmark maison enfin** (noter sur nos données).
- Même processus pour 1, 2 ou 4 Spark et pour toute combinaison de modèles, y compris des petits modèles pour les tâches simples.
- Les tests de charge sont automatisés (`python3 -m bench campagne`, phases 0 à 6, plus la phase 7 de qualité). Sur le duo, la configuration tourne sans erreur mais reste en no-go : trop lente au-delà d'une dizaine de développeurs.
- L'étape 4 décide, et c'est la plus longue à préparer : on écrit dès maintenant les cas de bugs, les questions-réponses, les ~30 questions RAG sur nos normes et les tickets de la phase 7.
- À trancher : les objectifs de service du [plan de tests de charge](plan-tests-charge.md), qui écrit les cas et quel matériel interne on peut utiliser (étape 4), les poids de la grille finale, le câblage des 4 Spark.

## Liens

- [Plan de tests de charge et de limites](plan-tests-charge.md) (étape 2, Tim) et la suite `bench/` : [PR #23](https://github.com/Ameno1215/localIA/pull/23), [README](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md), suivi des campagnes du duo dans l'[issue #33](https://github.com/Ameno1215/localIA/issues/33)
- [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) et `scripts/bench-public.py` : [PR #16](https://github.com/Ameno1215/localIA/pull/16) (benchmarks publics, étape 3, et plan du benchmark maison, étape 4)
- [Tableau des candidats](candidats-modeles.md) (étape 1)
- Observabilité : [issue #6](https://github.com/Ameno1215/localIA/issues/6) et ses sous-issues #7 (journal des profils), #8 (Prometheus, GPU), #9 (journal RAG), #10, #11 (rapport par profil), #12 (jeu d'évaluation)
- Charge et routage : [issue #17](https://github.com/Ameno1215/localIA/issues/17) (indicateur de charge par modèle), [issue #18](https://github.com/Ameno1215/localIA/issues/18) (modèle « auto » selon la difficulté)
- Serveur annexe : [PR #27](https://github.com/Ameno1215/localIA/pull/27)
- Installation actuelle en duo : [SPARK-DUO.md](../../SPARK-DUO.md), [vue d'ensemble](../architecture/vue-ensemble.md)
