# Suite de tests de charge et de limites

Cette suite automatise le plan de test du doc « Benchmark LLM — Cluster 4× DGX Spark », phases 0 à 7, jusqu'au tableau go / no-go. Elle tourne sur le PC de test (profil `pc-test`) comme sur le duo de DGX Spark décrit dans [SPARK-DUO.md](../SPARK-DUO.md) (profil `spark`).

Elle n'utilise que la bibliothèque standard de Python 3.11 ou plus récent : rien à installer, elle tourne hors ligne. Les commandes se lancent **depuis la racine du dépôt**.

```bash
python3 -m bench --help
```

## Avant de commencer

1. **Choisis le profil** dans [config.toml](config.toml). `pc-test` est le profil par défaut, sauf sur les machines listées dans `[profils_par_hote]` : le Spark 1 (`spark-4c7c`) prend d'office le profil `spark`. `--profil` ou `BENCH_PROFIL` passent toujours avant. Le rapport go / no-go ne lit que les résultats du profil demandé. Pour le duo, exporte `BENCH_PROFIL=spark` (ou passe `--profil spark`) si tu lances ailleurs que sur le Spark 1 et lance les phases 1 à 6 **sur le Spark 1, depuis le dossier duo** (`/home/admin_spark4c7c/data/ws/ia-locale-duo`) :
   - LiteLLM n'y écoute que sur `127.0.0.1:4000` ;
   - vLLM n'est ouvert qu'au câble et à Docker, et exige `VLLM_API_KEY`, que la suite lit dans `.env` (`cle_env` du rôle) ;
   - le duo sert un seul modèle, `qwen-local` : seul le rôle `code-agent` existe, et le rapport n'a pas de ligne « Genou de fast ».
   
   Avec `VLLM_MAX_SEQS=8` (profils de modèles actuels), vLLM ne traite que 8 requêtes à la fois : le genou de la phase 1 plafonne à 8, sous l'objectif de 15. Monte `VLLM_MAX_SEQS` dans le profil de modèle pour savoir ce que le duo tient vraiment.
2. **La clé** est lue dans `BENCH_CLE`, sinon dans `LITELLM_MASTER_KEY` (environnement, puis `.env`).
3. **Mets en place Prometheus et Grafana** avant la phase 1, comme le demande le plan. La suite lit elle-même `/metrics` sur chaque vLLM listé dans `metriques`, ce qui donne l'usage du cache KV, les préemptions et le taux de cache de préfixe.
4. **Calibre le générateur de prompts**, une fois par modèle, pour que les longueurs visées (4K, 32K, 64K tokens) soient justes :
   ```bash
   python3 -m bench calibrer
   ```

## Tout lancer d'un coup

Sur le Spark 1, dans `tmux` (la campagne dure environ 15 h, endurance de 8 h comprise) :

```bash
python3 -m bench campagne
```

La commande enchaîne les phases 0 à 6, puis affiche le tableau go / no-go. Chaque phase tourne dans son propre processus, avec ses journaux. Une phase en échec n'arrête pas les suivantes ; le bilan final dit lesquelles ont réussi, échoué ou été sautées, et il est enregistré dans `resultats/campagne-*.json`.

**Commence par un essai à blanc** de toute la chaîne, avec des paliers et des durées réduits (environ 1 h) :

```bash
python3 -m bench campagne --rapide
```

Les options utiles :
- `--phases 1-3,6` : ne jouer qu'une partie des phases ;
- `--endurance-heures 0` : sauter la phase 4 ;
- `--pannes-manuelles` : jouer aussi les pannes sans `commande` (câble débranché, Spark 2 redémarré), ce qui demande d'être devant le terminal ;
- `--arreter-sur-echec` : s'arrêter à la première phase en échec ;
- `--duo-allume` : phase 0 sans arrêter vLLM (pas de redémarrage de 11 min, mais des mesures moins propres).

Par défaut, la campagne tourne sans surveillance : la phase 5 ne joue que les pannes qui ont une `commande`. La phase 1 calibre d'abord si ce n'est pas déjà fait. Les réglages sont dans `[profils.<nom>.campagne]` de [config.toml](config.toml) :
- variables du réseau pour la phase 0 ;
- commande Docker de la phase 3 ;
- durée de l'endurance, nombre de développeurs virtuels et sondes thermiques de chaque nœud pour la phase 4 ;
- pannes de l'essai rapide.

## Les phases

| Phase | Commande | Durée (Spark) | Ce qui est mesuré |
|---|---|---|---|
| 0 Réseau | `./bench/reseau.sh` (voir plus bas) | ½ j | `ib_write_bw` par paire, NCCL `all_reduce_perf` sur 3 essais, pertes RoCE, relevé des nœuds |
| 1 Capacité | `python3 -m bench capacite` | 1 j / modèle | Genou de chaque modèle en direct sur vLLM, modes `froid` et `prefixe`, à 4K / 32K / 64K |
| 2 Charge mixte | `python3 -m bench charge --creer-cles` | 1–2 j | 10 → 20 → 30 → 45 développeurs virtuels à travers LiteLLM, contexte de 10K à 80K, temps de réflexion |
| 3 RAG | `python3 -m bench rag` (voir plus bas) | ½ j | Latence p95 des embeddings, du rerank sur 50 candidats et de Qdrant ; rappel@5 avec et sans reranker |
| 4 Endurance | `python3 -m bench charge --endurance 8 --devs 21` + sondes | 1 nuit | Dérive de latence par rapport à la 1re heure ; fréquence, ACPI, mémoire, extinctions |
| 5 Pannes | `python3 -m bench pannes` | ½ j | Durée d'impact vue par les clients, erreurs, modèle de repli |
| 6 Limites | `python3 -m bench limites` | ½ j | Prompt trop long, clé gourmande (429), `max_tokens` absent, appels d'outils mal formés |
| 7 Qualité | `python3 -m bench qualite [--vision]` | 2–3 j | Tickets internes résolus par OpenCode, contrôles C, questions vision |
| 0 à 6 | `python3 -m bench campagne` | ≈ 15 h | Toutes les phases à la suite, puis le rapport (voir plus haut) |
| — | `python3 -m bench rapport` | — | Tableau go / no-go à partir du dernier résultat de chaque phase |
| — | `python3 -m bench journaux` | — | Copie des journaux de la dernière heure (voir plus bas) |

Les résultats (JSON) et les rapports (Markdown) vont dans `bench/resultats/`, qui n'est pas versionné. Chaque commande accepte `--help`. Les durées et les paliers viennent de la config et se surchargent en ligne de commande, par exemple `--niveaux 1,4,16 --duree 60`.

### Phase 0 : le câble du duo

Depuis le Spark 1, avec le compte et l'IP du câble de chaque Spark :

```bash
NOEUDS="admin_spark4c7c@192.168.100.10 admin_spark19e5@192.168.100.11" IB_DEV=rocep1s0f0 IFACE=enp1s0f0np0 NCCL_HCA=rocep1s0f0,roceP2p1s0f0 ./bench/reseau.sh
```

Le script pilote les deux Spark en ssh, **y compris le Spark 1 lui-même**, et ne demande jamais de mot de passe. Au départ, il vérifie l'accès par clé à chaque nœud ; s'il manque, il s'arrête et affiche les commandes à lancer une fois. Sur le duo, depuis le Spark 1 :

```bash
ssh-copy-id admin_spark4c7c@192.168.100.10
```

```bash
ssh-copy-id admin_spark19e5@192.168.100.11
```

(précédées de `ssh-keygen -t ed25519` s'il n'y a pas encore de clé). La même clé sert aux journaux, aux sondes thermiques et à la panne `spark2-ray-worker`.

Ce que la phase vérifie, chaque point donnant ✅ ou ❌ :
- **`nccl_stable`** : écart de moins de 5 % entre les 3 essais NCCL ;
- **`nccl_debit`** : chaque essai NCCL dépasse `NCCL_MIN_GO_S`, mesuré sur les **gros messages** (la plus grande taille du balayage). La ligne `Avg bus bandwidth` de `all_reduce_perf` n'est pas utilisée : elle fait la moyenne de toutes les tailles, petites comprises, et sous-estime le lien d'un facteur 10. La latence des messages de 8 octets est relevée aussi : c'est ce que paie vLLM à chaque couche, pour chaque token. En dessous, NCCL est sans doute retombé en TCP (`NET/Socket`), stable mais lent ;
- **`ib_debit`** : `ib_write_bw` dépasse `IB_MIN_GBITS`. On attend 90 à 100 Gb/s pour une moitié du port (SPARK-DUO.md, section 3.4) ;
- **`zero_perte`** : aucun compteur `drop` ou `discard` n'augmente. Les trames `pause` (contrôle de flux RoCE, normal en charge) sont relevées à part, sans faire échouer la phase.

Les seuils valent 0 (pas de seuil) quand on lance le script à la main sans les fixer. En campagne, ils viennent du profil : 80 Gb/s et 10 Go/s sur le duo. Le plancher NCCL est une estimation, à ajuster après la première mesure.

La mesure doit se faire **pile arrêtée** : vLLM occupe 68 % de la mémoire GPU et utilise le même câble. La campagne arrête vLLM et le `ray-worker` du Spark 2, mesure, les relance (Spark 2 d'abord), puis attend que vLLM réponde avant la phase 1, soit environ 11 minutes. Elle relance même si la phase 0 échoue ou si tu fais Ctrl+C. `--duo-allume` mesure sans rien arrêter.

Chaque essai NCCL ou `ib_write_bw` est limité à `DELAI_ESSAI_S` (300 s par défaut) : au-delà, il est tué, noté en échec, et la phase continue. En fin de phase, même après Ctrl+C, les tests restés en vie sur les nœuds sont arrêtés. `mpirun` ne sert qu'à lancer les processus : il est cantonné à l'interface du câble, ce qui évite qu'Open MPI tente de passer par les réseaux Docker ou celui de l'équipe (bloqué par le pare-feu), cause classique de blocage. Le journal de chaque essai (`NCCL_DEBUG=INFO`) dit si NCCL passe en RDMA (`NET/IB`) ou en TCP (`NET/Socket`), ce que vérifie le contrôle **`nccl_rdma`**.

Avant de toucher à la pile, la campagne vérifie l'accès ssh et les outils de chaque Spark (`bench/reseau.sh --verifier`). S'il en manque, elle s'arrête en disant lesquels et laisse vLLM allumé. En cas d'échec d'un essai NCCL, la sortie de `mpirun` est affichée et gardée dans `bench/resultats/reseau-nccl-*.log`.

**Installer les outils, sur chacun des deux Spark** (Open MPI, `ib_write_bw`, `ethtool`) :

```bash
sudo apt install perftest ethtool openmpi-bin libopenmpi-dev
```

**Puis compiler `nccl-tests`, au même chemin sur les deux Spark** (`mpirun` lance `all_reduce_perf` au même endroit sur chaque nœud) :

```bash
sudo git clone https://github.com/NVIDIA/nccl-tests.git /opt/nccl-tests && sudo chown -R "$USER": /opt/nccl-tests
```

```bash
make -C /opt/nccl-tests -j MPI=1 MPI_HOME=/usr/lib/aarch64-linux-gnu/openmpi CUDA_HOME=/usr/local/cuda NVCC_GENCODE="-gencode=arch=compute_121,code=sm_121"
```

`sm_121` est l'architecture du GB10. Si la compilation ne trouve pas `nccl.h`, NCCL n'est pas installé sur le système (vLLM a le sien, dans son conteneur). Deux solutions :
- le paquet du dépôt CUDA de NVIDIA, s'il est proposé (`apt-cache policy libnccl-dev`) : `sudo apt install libnccl2 libnccl-dev` ;
- sinon, compiler NCCL dans `/opt/nccl`, puis ajouter `NCCL_HOME=/opt/nccl/build` à la commande `make` de nccl-tests :

```bash
sudo git clone https://github.com/NVIDIA/nccl.git /opt/nccl && sudo chown -R "$USER": /opt/nccl
```

```bash
make -C /opt/nccl -j src.build CUDA_HOME=/usr/local/cuda NVCC_GENCODE="-gencode=arch=compute_121,code=sm_121"
```

`reseau.sh` ajoute tout seul `/opt/nccl/build/lib` à `LD_LIBRARY_PATH` s'il existe, et le transmet à `mpirun` (autre dossier : `NCCL_HOME`). Pour un autre chemin que `/opt/nccl-tests/build`, ajoute `NCCL_TESTS = "…"` dans `[profils.spark.campagne.reseau]`.

Vérification sans rien couper :

```bash
python3 -m bench campagne --phases 0 --duo-allume
```

Ou seulement les outils :

```bash
NOEUDS="admin_spark4c7c@192.168.100.10 admin_spark19e5@192.168.100.11" IB_DEV=rocep1s0f0 IFACE=enp1s0f0np0 ./bench/reseau.sh --verifier
```

### Phase 1 : à quoi sert chaque mode

- **`froid`** : chaque requête envoie un prompt unique. C'est le pire cas, celui du premier tour sur un gros dépôt.
- **`prefixe`** : chaque client garde un historique fixe et n'ajoute qu'un suffixe de 2K tokens, comme une session OpenCode.

Pour comparer avec et sans cache de préfixe, relance vLLM sans `--enable-prefix-caching`, puis refais `--mode prefixe`.

Un palier « tient » quand trois conditions sont réunies :
- le taux d'erreur reste sous l'objectif ;
- la vitesse p95 de la requête la plus lente atteint `vitesse_min` du rôle ;
- le TTFT p95 respecte l'objectif (3 s en préfixe ; en froid, proportionnel à la longueur, jusqu'à 45 s à 64K).

### Phase 2 : les clés

`--creer-cles` crée une clé LiteLLM `bench-vdev-NN` par développeur virtuel, avec `max_parallel_requests` pris dans la config, puis les supprime à la fin. Sans cette option, tout le monde partage la clé maître et l'équité entre clés n'est pas testée. `--cles fichier.txt` permet de fournir ses propres clés.

### Phase 3 : la lancer dans le réseau docker

TEI et le reranker n'ont pas de port publié, ni sur le PC de test ni sur le Spark 1. On lance donc la phase avec l'image du serveur MCP (ajoute `--profil spark` sur le Spark) :

```bash
docker compose run --rm --no-deps -v ./bench:/b/bench -w /b mcp-docs python -m bench rag
```

Les questions du rappel@5 sont dans [donnees/questions_rag.jsonl](donnees/questions_rag.jsonl) : 28 questions en français sur la GlobalPlatform Card Specification v2.3.1 (Public Release), le seul document de `docs-internes` publié en accès libre ; les normes ISO/IEC 7816 et 14443, sous licence, et les supports internes en sont exclus. Chaque ligne donne le fichier attendu (`source`, un bout du nom) et la page du PDF (`page`, un entier, comme dans Qdrant) ; une question compte comme trouvée si l'un des 5 premiers morceaux vient de ce fichier et de cette page. `reponse` sert à la relecture. Les anciens exemples sur la norme fictive du dépôt sont dans [donnees/questions_rag_exemple.jsonl](donnees/questions_rag_exemple.jsonl), utilisés par les tests.

### Phase 4 : sondes thermiques

Lance une sonde par Spark **depuis une autre machine** (un poste), pour que le journal survive à une extinction :

```bash
ssh admin_spark4c7c@192.168.8.106 python3 - --periode 10 < bench/sonde_noeud.py > bench/resultats/sonde-spark1.csv
```

```bash
ssh admin_spark19e5@192.168.8.194 python3 - --periode 10 < bench/sonde_noeud.py > bench/resultats/sonde-spark2.csv
```

Puis analyse les journaux :

```bash
python3 -m bench thermique bench/resultats/sonde-*.csv
```

### Phase 5 : pannes

Chaque scénario de la config affiche sa consigne : tu provoques la panne et tu appuies sur Entrée. Avec `--executer`, la suite lance elle-même la `commande` du scénario, quand il en a une (sur le PC de test : arrêt de vLLM, redémarrage de LiteLLM ; sur le duo : redémarrage de vLLM, du `ray-worker` du Spark 2 par ssh, et de LiteLLM avec Postgres). Le duo n'a pas de modèle de repli : on mesure le temps de retour, à tenir sous 10 minutes. Passe `--cle <clé utilisateur>` pour vérifier qu'une vraie clé survit au redémarrage de LiteLLM et de Postgres.

### Phase 7 : tickets internes

Sur le duo, lance les tickets **depuis un poste** où OpenCode est configuré vers le Spark (`installer-opencode.sh`). Les questions vision (`--vision`) passent par LiteLLM : lance-les sur le Spark 1, avec un profil de modèle qui lit les images (Nemotron 3.5 Super VL).

Chaque dossier de [donnees/taches/](donnees/taches/) contient :
- un `tache.toml` avec la consigne, la commande de vérification, les fichiers protégés et les contrôles ;
- un `depot/` avec le code de départ.

[tampon-circulaire](donnees/taches/tampon-circulaire/) est un exemple en C. Ajoute 15 à 20 tickets clos de votre historique : pilotes SPI ou I2C, ISR, portage, bug de timing.

Pour chaque ticket, la suite :
1. copie le dépôt dans un dossier temporaire ;
2. lance `opencode run --auto` ;
3. remet les fichiers protégés à leur état d'origine (un agent qui modifie les tests est signalé) ;
4. décide de la réussite avec `verifier`, puis avec les `controles` (absence de `malloc`, cppcheck…).

⚠ L'agent exécute ses commandes sans demander : ne pointe jamais `taches` vers un vrai dossier de travail.

## Journaux

À la fin des phases `capacite`, `charge`, `rag`, `pannes` et `limites`, la suite copie les journaux de la période du test dans `bench/resultats/journaux/<phase>-<date>/`, avec un fichier par commande et un `bilan.json`. Elle le fait même si la phase échoue ou si tu l'interromps avec Ctrl+C.

Les commandes viennent de la section `journaux.commandes` du profil. Sur le duo :
- `vllm` et `litellm` : leurs journaux depuis le début de la phase ;
- `vllm-demarrage` : arguments, cache de préfixe, MTP, mémoire KV ;
- `spec-decoding` : taux d'acceptation du MTP et taux de réussite du cache de préfixe ;
- `spark2-ray-worker` et `spark2-gpu` : le Spark 2, par ssh sur le câble ;
- `ray`, `gpu`, `memoire`, `conteneurs` : l'état du duo ;
- `reglages` et `version` : les variables `VLLM_*` et `DUO_*` de `.env` (avec `VLLM_API_KEY` masquée), et le commit utilisé.

Une commande qui échoue n'arrête rien, et son code de retour est noté dans `bilan.json`. Pour désactiver la collecte : `--sans-journaux`. Dans le conteneur de la phase 3, elle est sautée automatiquement.

À la main, par exemple après un incident :

```bash
python3 -m bench journaux --minutes 120
```

Relis le dossier avant de le transmettre : les journaux de LiteLLM peuvent contenir des noms de clés ou d'utilisateurs.

## Tester la suite elle-même

Un faux serveur imite vLLM, LiteLLM, TEI et Qdrant, ce qui permet de valider toutes les phases sans GPU (environ 1 minute) :

```bash
python3 -m unittest bench.tests.test_bench -v
```
