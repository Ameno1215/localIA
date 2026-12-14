# Référence du duo Spark (10 au 14/12/2026)

> **Date** : 2026-12-14 · **Auteur** : Antonin · **Statut** : à jour

## Contexte

Première référence complète du duo (2 Spark, vLLM TP2 sur Ray) après le diagnostic réseau du 9/12 et le réglage de vLLM du 10/12. Elle sert de point de comparaison pour les prochains modèles et pour l'architecture avec serveur annexe.

- Modèle : Qwen3.8-Flash-Next-NVFP4, image `eugr/spark-vllm:nightly-20261015`, expert parallel, cache de préfixe.
- Réglages : `VLLM_MAX_SEQS=16`, `--kv-cache-memory 12884901888` (12 Gio, 959 120 tokens), `--max-num-batched-tokens 8192`, `VLLM_GPU_UTIL=0.68`, MTU 9000, `NCCL_IGNORE_CPU_AFFINITY=1`, deux HCA.
- Configuration complète (sans secrets) : [config/references/duo-20261210.env](../../config/references/duo-20261210.env) ; profil : [config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env](../../config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env).
- Résultats bruts dans [2026-12-14-reference-duo/](2026-12-14-reference-duo/) (copies de `bench/resultats/` et des résumés des benchmarks publics ; les listes de documents retrouvés par le RAG sont retirées).

## Contenu

### Réseau (phase 0, deux passages)

| | 10/12 | 11/12 | Seuil |
|---|---|---|---|
| NCCL all-reduce, gros messages (3 essais) | 22,9 / 23,0 / 22,9 Go/s | 22,7 / 22,8 / 22,6 Go/s | ≥ 10 |
| Écart entre essais | 0,6 % | 0,8 % | < 5 % |
| `ib_write_bw` Spark 1 → 2 | 109 Gb/s | 109 Gb/s | ≥ 80 |
| Latence NCCL 8 octets | 23–32 µs | 24–36 µs | — |
| Transport / pertes RoCE | NET/IB, 0 | NET/IB, 0 | 0 |

Le réseau n'est plus le facteur limitant (issue #32, fermée le 14/12).

### Campagnes de référence (`--protocole reference`, phases 0-3 et 6)

Phase 1, mode cache de préfixe à 32K : TTFT p95 / vitesse p95 par client / débit total.

| Clients | 1er passage (10/12) | 2e passage (11/12) |
|---|---|---|
| 1 | 0,8 s / 32,4 / 30 tok/s | 1,2 s / 27,4 / 27 tok/s |
| 4 | 1,4 s / 22,8 / 79 tok/s | 2,0 s / 20,4 / 73 tok/s |
| 8 | 2,5 s / 16,3 / 113 tok/s | 4,2 s / 14,4 / 104 tok/s |
| 16 | 7,1 s / 5,8 / 136 tok/s | 12,3 s / 5,6 / 124 tok/s |
| 64K, 4 clients | 1,4 s | 38 s |

Phase 2, TTFT p95 : 19,6 s à 10 devs et 182 s à 30 devs le 10/12, contre 29,5 s et 291 s le 11/12 ; 0 erreur, 0 préemption.
Phase 3 : rappel@5 93 % avec reranker, 82 % sans (28 questions). Rerank p95 114 ms à 1 requête et 586 ms à 8 seul ; 381 ms et 2,6 s pendant la campagne.

Le 2e passage était à moitié lent : la sonde l'a classé rapide de justesse (28,1 tok/s au p95, seuil 28). Il ne mesure donc pas l'écart normal entre deux passages. Le mode lent peut aussi apparaître en cours de service : sonde à 24,9 tok/s le 11/12 à 15:54, sans relance depuis la veille. La sonde du 13/12 a été faite au seuil de 30 tok/s (30,5, rapide du premier coup).

### Endurance 8 h (13 au 14/12, 21 devs, contexte moyen d'environ 48K)

- Tenue : pas d'extinction, 0 préemption, swap +0 Go, fréquence GPU au plus bas 2 457 MHz (Spark 1) et 2 398 MHz (Spark 2).
- ACPI au maximum : 90,9 °C sur Spark 1 (seuil 90, 4 relevés sur 2 883), 81,1 °C sur Spark 2.
- Dérive +253 % et 9,9 % d'erreurs (délais client) : la charge est bien au-delà de la capacité, le duo est saturé du début à la fin. 1re heure : TTFT p50 88 s, 45 tok/s au total. Heures 2 à 8 : TTFT p50 93 à 157 s, 17 à 23 tok/s au total.
- Les erreurs arrivent en rafales toutes les 60 min (minutes 70, 130, 190…) : effet périodique à expliquer.

Go / no-go (14/12) : NO-GO, 9 ✅, 5 ❌, 1 ⏳. Les ❌ : genou code-agent à 4 sessions, TTFT p95 296 s à 30 devs, rerank p95 8,6 s à 32 en parallèle, endurance, clé gourmande.

### Benchmarks publics (banc corrigé le 30/11, budget de sortie 131 072 tokens)

| Mesure | Avant (novembre) | Décembre |
|---|---|---|
| Vitesse, TTFT p95 à 1 / 8 / 16 / 32 clients | 1,7 s / 3,8 s (13/11) ; 36 s / 94 s / 243 s à 8 / 16 / 32 (24/11) | 0,85 s / 3,7 s / 7,0 s / 60 s |
| Débit total à 16 clients | 70 tok/s (24/11) | 164 tok/s |
| IFEval (prompt / instruction strict) | 89,6 / 90,8 et 91,1 | 90,8 / 91,8 |
| HumanEval / HumanEval+ | 93,3 / 90,9 | 93,9 / 92,1 |
| MBPP / MBPP+ | 94,2 / 82,0 | 95,5 / 82,8 |
| MMLU-Pro / GPQA Diamond | 86,1 / 81 (30/11) | non refait |

Le réglage du duo ne change pas les réponses du modèle : les scores de qualité sont identiques au bruit près, la vitesse sous charge est bien meilleure.

Aider polyglot : 51 exercices sur 225 en 12 h (environ 79 min par exercice). Sur les 38 exercices terminés en novembre et en décembre, la réussite au 2e essai passe de 58 % (budget 16K, environ 31 min par exercice) à 92 % (budget 131K, environ 66 min par exercice). Le gain vient du budget de sortie : avec 16K, la réflexion du modèle était coupée.

## Ce qu'on en retient

- Le duo tient la durée et le réseau est stable. La capacité réaliste est de 4 à 8 développeurs simultanés, pas 20 à 30.
- Le seuil de la sonde de démarrage doit passer de 28 à 30 tok/s (p95) pour écarter l'état à moitié lent.
- Le budget de sortie (`max_tokens`) pèse lourd sur la qualité des tâches difficiles et sur la charge : à choisir pour les outils des développeurs et LiteLLM.
- À faire : expliquer les rafales d'erreurs horaires de l'endurance ; refaire la phase 0 après quelques semaines de service ; finir Aider (174 exercices, environ 40 h) un prochain week-end.
- Archive complète (journaux, sondes, diagnostic réseau du 9/12) : `~/reference-duo-20261210.tar.gz` sur le Spark 1, hors dépôt.

## Liens

- Issue #32 (réseau), PR #41 (sonde de démarrage et protocole de référence), PR #43 (profil de référence).
- [processus/plan-tests-charge.md](../processus/plan-tests-charge.md), [processus/benchmark-modeles.md](../processus/benchmark-modeles.md).
