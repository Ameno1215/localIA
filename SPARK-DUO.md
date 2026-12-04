# Deux DGX Spark reliés par le câble (duo)

> ✅ **Validé le 09/11/2026 sur les deux Spark** (Spark 1 `spark-4c7c`, Spark 2 `spark-19e5`), sans serveur annexe :
> - Ray voit 2 GPU, NCCL passe par le câble en RDMA (`NET/IB : Using [0]rocep1s0f0`) ;
> - **Nemotron 3.5 Super 120B** : les 5 tests de `02-verifier-spark.sh` OK, 32 tok/s pour une requête, 34 Gio de cache KV par Spark ;
> - **Qwen3.8-Flash-Next NVFP4** (profil `qwen3.8-flash-next-nvfp4-duo`) : démarre, 21,5 Gio de cache KV par Spark. Tests de qualité et de débit à finir.

Ce qui tourne où :

```
Postes ──HTTPS──> Spark 1 : Caddy, Open WebUI, LiteLLM, Postgres, Qdrant, MCP, TEI (embeddings + reranker)
                           + vLLM (tête Ray, moitié du modèle)
                              ║ câble QSFP, 192.168.100.10 ⇄ 192.168.100.11
                  Spark 2 : ray-worker (autre moitié du modèle), rien d'autre
```

Un serveur annexe pour décharger le Spark 1 reste possible plus tard (annexe en fin de document), mais il n'est pas nécessaire.

## 1. Pourquoi le duo

| | Un modèle sur les deux Spark (ce document) | Un modèle complet sur chaque Spark |
|---|---|---|
| Taille de modèle | jusqu'à ~150 Go de poids, les autres services restant sur le Spark 1 | ~85 Go max, comme aujourd'hui |
| Vitesse d'une requête | proche d'un seul Spark : chaque couche échange des données par le câble | celle d'un seul Spark |
| Requêtes en parallèle | comme un Spark, avec plus de place pour le contexte | **deux fois plus** |
| Câble | indispensable | inutile |
| Mise en place | Ray, NCCL, réseau : ce document | décommenter la 2e entrée `qwen-local` de `config/litellm.yaml` |

Le duo sert à **faire tenir un modèle plus capable**, pas à aller plus vite.

## 2. Deux dossiers : le duo à côté de l'installation « 1 Spark »

On ne change pas de branche dans le dossier qui marche : on clone le dépôt une deuxième fois, sur la branche `spark-duo`. Les deux dossiers partagent les **mêmes données** (modèles, comptes, clés, index), mais **un seul tourne à la fois**.

| | Spark 1 | Spark 2 |
|---|---|---|
| Compte de service | `admin_spark4c7c` | `admin_spark19e5` (un autre Spark : `whoami`) |
| IP sur le réseau de l'équipe | `192.168.8.106` | `192.168.8.194` |
| **IP sur le câble** (celles du `.env`) | `192.168.100.10` et `192.168.101.10` | `192.168.100.11` et `192.168.101.11` |
| Dossier 1 Spark (on n'y touche pas) | `/home/admin_spark4c7c/data/ws/ia-locale` | (aucun) |
| Dossier duo | `/home/admin_spark4c7c/data/ws/ia-locale-duo` | `/home/admin_spark19e5/data/ws/ia-locale-duo` |
| Données (`WS_DIR`) | `/home/admin_spark4c7c/data/ws` (**le même** pour les deux dossiers) | `/home/admin_spark19e5/data/ws` |

**Pourquoi deux dossiers ne se gênent pas.** Docker Compose nomme le projet d'après le dossier : `ia-locale` et `ia-locale-duo` ont des conteneurs distincts, et un `docker compose down` dans l'un n'arrête pas l'autre. Mais ils publient les mêmes ports et écrivent dans les mêmes bases : **arrêter l'un avant de démarrer l'autre** (deux Postgres sur le même dossier l'abîmeraient). Les données sont dans `WS_DIR`, pas dans le dossier du projet : comptes Open WebUI, clés LiteLLM, index et certificat Caddy sont retrouvés tels quels.

**Ce qui diffère** : seulement `.env` et `.env.vllm` (non suivis par git).

| Réglage | Dossier 1 Spark | Dossier duo, Spark 1 | Dossier duo, Spark 2 |
|---|---|---|---|
| Branche | `spark` | `spark-duo` | `spark-duo` |
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.spark.yml` | `docker-compose.yml:docker-compose.spark.yml:docker-compose.spark-duo.yml` | `docker-compose.spark-worker.yml` |
| `WS_DIR` | `/home/admin_spark4c7c/data/ws` | le même (**chemin absolu**) | `/home/admin_spark19e5/data/ws` |
| `VLLM_IMAGE` | celle du profil | **une image avec Ray** : `eugr/spark-vllm:nightly-20261015` | la même |
| `VLLM_GPU_UTIL` | celle du profil (0.74) | **0.68** (section 8) | la même |
| `VLLM_API_KEY` | vide | une clé (`openssl rand -hex 16`) | la même |
| `DUO_*` | absents | remplis (section 3.5) | **identiques** au Spark 1 |
| Secrets (`LITELLM_MASTER_KEY`, `POSTGRES_PASSWORD`, `WEBUI_SECRET_KEY`, `MCP_TOKEN`), `SPARK_HOSTNAME` | les vôtres | **identiques** | sans effet |

⚠ **`vllm/vllm-openai` (l'image officielle) ne contient pas Ray** : le duo s'arrête alors sur « Ray absent de l'image » (ou `ray: command not found`). Garder `eugr/spark-vllm`, ou toute image qui fournit la commande `ray`.

## 3. Brancher et configurer le câble (les deux Spark)

### 3.1 Un câble suffit

Chaque Spark a une carte ConnectX-7 avec deux ports QSFP. La carte plafonne à ~200 Gb/s au total, quel que soit le nombre de câbles : **un seul câble**, branché sur le **même port des deux côtés** (les noms d'interface sont alors identiques, et un seul `.env` sert aux deux).

### 3.2 Repérer les interfaces (chaque Spark)

```bash
ibdev2netdev
```

Sortie sur nos Spark (câble sur le premier port) :

```
rocep1s0f0 port 1 ==> enp1s0f0np0 (Up)
rocep1s0f1 port 1 ==> enp1s0f1np1 (Down)
roceP2p1s0f0 port 1 ==> enP2p1s0f0np0 (Up)
roceP2p1s0f1 port 1 ==> enP2p1s0f1np1 (Down)
```

Le port branché apparaît **deux fois** en `(Up)` : la carte est reliée au processeur par deux liens PCIe, chacun avec son interface. À gauche la carte RDMA (`DUO_HCA`), à droite l'interface réseau (`DUO_INTERFACE`, netplan). Aucune ligne `(Up)` : câble mal enfoncé ou mauvais type (il faut un câble QSFP direct, 200 Gb/s).

### 3.3 Adresses fixes sur le câble (chaque Spark)

Deux petits réseaux privés, **séparés du réseau de l'équipe** (`192.168.8.x`). Le `/24` veut dire « les 254 adresses `192.168.100.1` à `.254` sont joignables directement par ce câble ».

Spark 1 :

```bash
sudo tee /etc/netplan/40-qsfp.yaml >/dev/null <<'NETPLAN'
network:
  version: 2
  ethernets:
    enp1s0f0np0:
      addresses: [192.168.100.10/24]
      mtu: 9000
    enP2p1s0f0np0:
      addresses: [192.168.101.10/24]
      mtu: 9000
NETPLAN
sudo chmod 600 /etc/netplan/40-qsfp.yaml && sudo netplan apply
```

Spark 2 : le même fichier avec `192.168.100.11/24` et `192.168.101.11/24`.

`mtu: 9000` (trames « jumbo ») : la valeur que le guide NVIDIA ([Connect multiple Sparks](https://build.nvidia.com/spark/connect-multiple-sparks/advance), `--topology direct --mtu 9000`) et `eugr/spark-vllm-docker` appliquent pour deux Spark reliés en direct. Sans elle, l'interface reste à 1500 et RoCE envoie des paquets de 1024 octets au lieu de 4096. **Les deux Spark doivent avoir le même MTU.** `netplan apply` coupe le câble quelques secondes : le faire duo arrêté.

Vérifier sur chaque Spark : `ip -br addr | grep 192.168.10` montre les deux adresses, interfaces `UP`.

### 3.4 Tester le lien (depuis le Spark 1)

```bash
ping -c3 192.168.100.11
ping -c3 192.168.101.11
ssh admin_spark19e5@192.168.100.11 hostname     # servira aux copies
```

Pings jumbo (MTU 9000 des deux côtés) : `ping -c3 -M do -s 8972 192.168.100.11` et `ping -c3 -M do -s 8972 192.168.101.11`.

### 3.6 Vérifier le câble et son débit RDMA

Sur **chaque** Spark (lecture seule) : interfaces `(Up)`, IP, MTU 9000, MTU RDMA 4096, index GID, sous-réseaux, pare-feu.

```bash
./scripts/spark-duo/verifier-reseau.sh 192.168.100.11 192.168.101.11   # sur le Spark 1 (IP du Spark 2)
./scripts/spark-duo/verifier-reseau.sh 192.168.100.10 192.168.101.10   # sur le Spark 2 (IP du Spark 1)
```

Débit RDMA réel, **les deux moitiés en même temps** (paquet `perftest`, duo arrêté). Chaque moitié passe par son propre lien PCIe et plafonne à ~100 Gb/s : il faut les deux pour atteindre les ~200 Gb/s du câble.

```bash
# Spark 2 (serveur), les deux en même temps
ib_write_bw -d rocep1s0f0   -p 18515 -q 4 -R --report_gbits &
ib_write_bw -d roceP2p1s0f0 -p 18516 -q 4 -R --report_gbits &
wait

# Spark 1 (client)
ib_write_bw -d rocep1s0f0   -p 18515 -q 4 -R --report_gbits 192.168.100.11 &
ib_write_bw -d roceP2p1s0f0 -p 18516 -q 4 -R --report_gbits 192.168.101.11 &
wait
```

Attendu : ~95 à 110 Gb/s par moitié (colonne `BW average`), donc ~190 à 200 Gb/s au total. Nettement moins sur une moitié : MTU, câble, ou port d'une autre vitesse (`ibv_devinfo -v -d rocep1s0f0 | grep active_speed`). Latence : `ib_write_lat -d rocep1s0f0 -R` / `ib_write_lat -d rocep1s0f0 -R 192.168.100.11`, ~1,5 µs attendu.

### 3.5 Valeurs du `.env` (Spark 1, puis copiées sur le Spark 2)

```bash
DUO_INTERFACE=enp1s0f0np0                  # première interface (Up) : Ray, Gloo, démarrage de NCCL
DUO_HCA=rocep1s0f0,roceP2p1s0f0            # les deux cartes RDMA (Up) : NCCL répartit le trafic sur les deux
DUO_IP_TETE=192.168.100.10                 # ⚠ IP du CÂBLE, pas 192.168.8.106
DUO_IP_WORKER=192.168.100.11               # ⚠ IP du CÂBLE, pas 192.168.8.194
DUO_NCCL_DEBUG=INFO                        # premier test : montre si NCCL passe par le câble ; WARN ensuite
```

Avec l'IP du réseau de l'équipe dans `DUO_IP_TETE`, le Spark 1 affiche `Local node IP: 192.168.8.106` et attend le Spark 2 indéfiniment (le pare-feu bloque, et le trafic ne passerait pas par le câble).

NCCL utilise l'index GID 3 (RoCE v2 sur IPv4, la valeur du GB10). Vérification : `show_gids | grep 192.168.100` montre `v2` à l'index 3 ; sinon, mettre le bon index dans `DUO_GID_INDEX`.

## 4. Pare-feu (les deux Spark)

En duo, vLLM et Ray sont sur le réseau de l'hôte, et **Ray n'a aucune authentification** : quiconque atteint son port peut exécuter du code. On autorise tout sur le câble, et rien d'autre que le nécessaire depuis le réseau de l'équipe. Autoriser SSH **avant** d'activer, sinon on perd la session.

Les deux Spark :

```bash
sudo ufw allow ssh
sudo ufw allow in on enp1s0f0np0           # le câble, 1re moitié
sudo ufw allow in on enP2p1s0f0np0         # le câble, 2e moitié
```

Spark 1 seulement (LiteLLM et le MCP, dans Docker, joignent vLLM sur l'hôte) :

```bash
sudo ufw allow from 172.16.0.0/12 to any port 8000 proto tcp
```

Puis les deux Spark :

```bash
sudo ufw default deny incoming && sudo ufw enable
sudo ufw status
```

Open WebUI (8443) et l'API (443) restent joignables : Docker ouvre lui-même les ports qu'il publie. Le panneau web (port 7000) n'écoute que sur `127.0.0.1`, il n'est pas concerné. `VLLM_API_KEY` reste obligatoire : vLLM refuse toute requête `/v1` sans la clé (LiteLLM et l'indexation la reçoivent automatiquement).

## 5. Préparer les dossiers

### 5.1 Spark 1 : le dossier duo

L'installation actuelle peut continuer de tourner pendant cette étape.

```bash
cd /home/admin_spark4c7c/data/ws
git clone -b spark-duo https://github.com/Ameno1215/localIA.git ia-locale-duo
cd ia-locale-duo
cp ../ia-locale/.env ../ia-locale/.env.vllm .
chmod 600 .env
nano .env
```

Dans ce `.env`, régler (le bloc « Duo » est en bas de `.env.spark.example`) :

```bash
WS_DIR=/home/admin_spark4c7c/data/ws
COMPOSE_FILE=docker-compose.yml:docker-compose.spark.yml:docker-compose.spark-duo.yml
VLLM_IMAGE=eugr/spark-vllm:nightly-20261015
VLLM_GPU_UTIL=0.68
VLLM_SPEC_ARGS=                            # premier test sans décodage spéculatif ; à remettre une fois le duo validé
VLLM_API_KEY=<résultat de : openssl rand -hex 16>
# + le bloc DUO_* de la section 3.5
```

Vérifier : `docker compose config --services` liste `vllm`, `litellm`, `open-webui`, `caddy`…

### 5.2 Les droits sur `WS_DIR` (Spark 1)

`modeles.py telecharger` tourne sous le compte de service : `models/` doit lui appartenir, sinon le téléchargement échoue (`Permission denied: '/work/models/…'`). Ne donner au compte que les dossiers remplis à la main :

```bash
cd /home/admin_spark4c7c/data/ws
sudo chown -R admin_spark4c7c: models loras docs-internes
```

**Jamais** `chown -R` sur tout `WS_DIR` : `postgres/` doit rester à l'utilisateur 70 (sinon la base ne démarre plus) ; `cache`, `caddy`, `open-webui`, `qdrant` sont gérés par les conteneurs.

### 5.3 Spark 2 : le dossier duo

En tant que `admin_spark19e5` (membre du groupe `docker`) :

```bash
mkdir -p ~/data/ws/{models,loras,cache/vllm,cache/flashinfer,cache/triton}
cd ~/data/ws
git clone -b spark-duo https://github.com/Ameno1215/localIA.git ia-locale-duo
```

Ces dossiers sont créés à la main parce que le conteneur `ray-worker` les monte : sans eux, Docker les créerait au nom de root.

### 5.4 Copier configuration et modèles par le câble (depuis le Spark 1)

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
rsync -a --info=progress2 /home/admin_spark4c7c/data/ws/models/ admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/models/
```

Le dossier `models` entier est copié exprès : un profil peut utiliser plusieurs dossiers (modèle + brouillon de décodage spéculatif). Par le câble : Nemotron + brouillon (~80 Go) et Qwen3.8-Flash-Next (~133 Go) passent en quelques minutes chacun. Lancer le `rsync` **après** la fin des téléchargements.

### 5.5 Spark 2 : rétablir ses deux lignes

Le `.env` copié porte les valeurs du Spark 1 : **à refaire après chaque copie**.

```bash
cd ~/data/ws/ia-locale-duo
sed -i 's|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.spark-worker.yml|; s|^WS_DIR=.*|WS_DIR=/home/admin_spark19e5/data/ws|' .env
grep -E "^(COMPOSE_FILE|WS_DIR|VLLM_IMAGE|VLLM_MODEL|DUO_IP)" .env
docker compose config --services           # doit afficher seulement : ray-worker
docker compose pull
```

Seuls comptent, sur le Spark 2 : le **nom du dossier du modèle** (identique grâce au `rsync`) et `WS_DIR`. Dans les conteneurs, les modèles sont toujours vus sous `/models/…`.

## 6. Démarrer (bascule)

Le service est coupé pendant le chargement du modèle (2 à 4 minutes).

```bash
# Spark 1 : arrêter l'installation 1 Spark (et le panneau web s'il tourne : Ctrl+C dans son terminal)
cd /home/admin_spark4c7c/data/ws/ia-locale && docker compose down

# Spark 2
cd ~/data/ws/ia-locale-duo && docker compose up -d

# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && docker compose up -d
docker compose logs -f vllm
```

Attendu dans les journaux, dans l'ordre :

1. `Local node IP: 192.168.100.10` (sinon : `DUO_IP_TETE`, section 3.5) ;
2. `Attente du Spark 2…` quelques secondes, puis `Cluster prêt : 2 GPU` ;
3. avec `DUO_NCCL_DEBUG=INFO`, une ligne `NET/IB : Using [0]rocep1s0f0:1/RoCE [1]roceP2p1s0f0:1/RoCE` (**les deux** moitiés : avec `[0]` seul, NCCL n'utilise que la moitié du câble) et des lignes `via NET/IB` : NCCL passe par le câble en RDMA. `NET/Socket` signifierait TCP : ça marche, mais bien plus lentement (vérifier `DUO_HCA`). Extraire ces lignes : `docker compose logs vllm | grep -E "NET/IB|NET/Socket|via NET"` ;
4. `Available KV cache memory: … GiB` (la place pour le contexte, par Spark) ;
5. `Application startup complete` : **c'est prêt**. Ctrl+C ne quitte que les journaux.

Si une `Traceback` est suivie de nouveau de `Attente du Spark 2…`, vLLM a planté et redémarre : voir la section 9.

Vérifications (Spark 1, dossier duo) :

```bash
docker compose exec vllm ray status        # 2 nœuds, 2.0 GPU
./scripts/02-verifier-spark.sh             # 5 lignes [OK] : chat, outil, débit, embeddings, reranker
docker compose logs vllm | grep -E "KV cache size|Maximum concurrency"
```

Puis une question dans Open WebUI (`https://<SPARK_HOSTNAME>:8443`). `nvidia-smi` sur le Spark 2 pendant la réponse : le GPU travaille.

Une fois validé, remettre `DUO_NCCL_DEBUG=WARN` (journaux plus courts) sur les deux Spark.

## 7. Changer de modèle

Exemple avec Qwen3.8-Flash-Next (déjà téléchargé et copié sur le Spark 2, section 5.4).

Spark 1 :

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
git pull
./scripts/modeles.py utiliser qwen3.8-flash-next-nvfp4-duo --sans-redemarrer
grep -E "^(VLLM_MODEL|VLLM_IMAGE|VLLM_GPU_UTIL)=" .env    # image avec Ray, 0.68
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
```

Spark 2 : rétablir ses deux lignes (section 5.5), puis :

```bash
docker compose pull && docker compose up -d --force-recreate
```

Spark 1 :

```bash
docker compose pull vllm && docker compose up -d --force-recreate vllm
docker compose logs -f vllm
./scripts/modeles.py confirmer     # attend vLLM, note le profil actif (historique, métriques), lance l'évaluation fixe
```

**Un nouveau modèle** : `./scripts/modeles.py telecharger <profil>` sur le Spark 1, puis le `rsync` de la section 5.4. Pour écrire un profil duo, partir de `config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env` : image avec Ray, `VLLM_GPU_UTIL=0.68`. Le passage sur deux GPU (`--tensor-parallel-size 2`) est ajouté par `scripts/spark-duo/tete.sh`, pas par le profil.

### Journaux et métriques en duo

Tout est sur le Spark 1 (voir GUIDE.md, « Comparer les modèles ») : Prometheus y lit vLLM (sur l'hôte) et, par le câble,
le `gpu-exporter` et le `node-exporter` du Spark 2 (lancés par `docker-compose.spark-worker.yml`, ports 9835 et 9100,
autorisés par la règle ufw du câble, bloqués sur le réseau de l'équipe). Leur adresse vient de `DUO_IP_WORKER` :
`./scripts/modeles.py confirmer` (ou `utiliser`) écrit la cible. Vérifier : `curl -s 192.168.100.11:9835/metrics | head` depuis le Spark 1.

## 8. Mémoire et fenêtre de contexte

- **Chaque Spark porte la moitié des poids et la moitié du cache KV** (le contexte). Chaque couche est coupée en deux : pour chaque jeton, une moitié de son cache est sur le Spark 1 et l'autre sur le Spark 2. Le contexte ne va pas « là où il y a de la place ».
- **`VLLM_GPU_UTIL` est un budget par Spark, le même pour les deux.** Au démarrage, vLLM refuse de partir si ce budget dépasse la mémoire libre d'un des deux Spark (`Free memory on device … is less than desired GPU memory utilization`).
- **Le Spark 1 décide** : il porte aussi Open WebUI, le RAG, Postgres et la tête Ray. Mesuré : 86 à 89 Gio libres sur 121,7, contre 110 sur le Spark 2. D'où **0.68** (≈ 83 Gio), au lieu de 0.74 en mode 1 Spark. Chaque Spark ne portant que la moitié des poids, c'est largement suffisant.

Mesures du 09/11/2026, à 0.68, par Spark :

| Modèle | Poids + mémoire hors PyTorch | Cache KV (contexte) |
|---|---|---|
| Nemotron 3.5 Super 120B NVFP4 | 44 Gio | 34 Gio |
| Qwen3.8-Flash-Next NVFP4 | 59 Gio | 21,5 Gio |

Pour gagner de la place : déplacer TEI (embeddings + reranker) et Qdrant sur le Spark 2 (la mémoire libre s'équilibre, et `VLLM_GPU_UTIL` peut monter sur les deux), ou passer le cache KV en fp8 (`--kv-cache-dtype fp8`, environ deux fois plus de contexte, à tester sur la qualité).

## 9. Dépannage

| Symptôme | Cause et solution |
|---|---|
| `Attente du Spark 2…` sans fin, et `Local node IP: 192.168.8.x` | `DUO_IP_TETE` / `DUO_IP_WORKER` sur les IP du réseau de l'équipe : mettre celles du câble (3.5) dans le `.env` **des deux** Spark, puis relancer (Spark 2 d'abord) |
| `Attente du Spark 2…` sans fin, IP du câble correcte | Sur le Spark 2 : `docker compose logs --tail 50 ray-worker`. Vérifier `COMPOSE_FILE` et `WS_DIR` (5.5), le pare-feu (section 4), `ping 192.168.100.10` |
| `Ray absent de l'image` ou `ray: command not found` | Image sans Ray (`vllm/vllm-openai`) : `VLLM_IMAGE=eugr/spark-vllm:nightly-20261015` sur les deux Spark |
| `Free memory on device cuda:0 (… GiB) on startup is less than desired GPU memory utilization` | D'abord vider le cache disque (laissé par un gros téléchargement ou un `rsync`) sur les deux Spark : `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'`. Si le chiffre ne bouge pas : baisser `VLLM_GPU_UTIL` sous « Gio libres ÷ 121,7 » (0.68 pour 86 Gio) sur les deux Spark |
| `NET/Socket` au lieu de `NET/IB` dans les journaux | `DUO_HCA` faux ou `/dev/infiniband` absent : `ibdev2netdev` (3.2) |
| `NET/IB : Using [0]rocep1s0f0` sans `[1]roceP2p1s0f0` | NCCL n'utilise qu'une moitié du câble (~100 Gb/s) : `DUO_HCA` doit lister les deux cartes, et chaque moitié avoir son IP (3.3, 3.6) |
| Débit plus bas qu'attendu | Section 11 : décodage spéculatif, MTU 9000, mode sans Ray |
| `DUO_BACKEND=mp` : la tête attend sans fin | Le conteneur `ray-worker` du Spark 2 a-t-il `DUO_BACKEND=mp` ? `docker compose logs --tail 50 ray-worker` sur le Spark 2 ; mêmes `.env` et `.env.vllm` des deux côtés (5.5) |
| `modeles.py telecharger` : `Permission denied: '/work/models/…'` | `models/` appartient à root : section 5.2 |
| `-bash: c2: No such file or directory` (ou tout `<…>`) | Un exemple de commande a été collé sans remplacer `<…>` |

## 10. Revenir à l'installation 1 Spark

À tout moment, rien n'a été modifié dans l'ancien dossier :

```bash
# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && docker compose down
# Spark 2
cd ~/data/ws/ia-locale-duo && docker compose down
# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale && docker compose up -d
```

Pendant le duo, lancer **toutes** les commandes (`docker compose …`, `./scripts/…`, le panneau web) depuis le dossier duo : lancées depuis l'ancien dossier, elles agiraient sur l'installation 1 Spark.

## 11. Vitesse : ce qu'il faut attendre et comment l'améliorer

**Le duo ne rend pas une requête plus rapide qu'un Spark seul** (section 1). À chaque jeton, chaque couche échange des petits messages par le câble : c'est la *latence* du lien qui coûte, pas son débit. On gagne surtout en taille de modèle et en requêtes en parallèle.

Ordres de grandeur, 1 requête, 2 Spark en TP2 (mesures publiques, forum NVIDIA, octobre-novembre 2026) :

| Modèle | Sans décodage spéculatif | Avec | Source |
|---|---|---|---|
| Qwen3.8-Flash-Next NVFP4 | ~22 à 30 tok/s (1 req.), ~140 tok/s cumulés à 8 req. | ~31 tok/s (MTP 1 jeton), 45,7 tok/s annoncés par la recette MiaAI-Lab | [recette et mesures 2 Spark](https://forums.developer.nvidia.com/t/qwen3-8-flash-next-nvfp4-on-2x-dgx-spark-recipe-benchmarks-and-the-patch-it-needs-to-load/382634) |
| DeepSeek-V4-Flash | | ~40 tok/s (DSpark, 5 jetons), ~67 tok/s cumulés à 4 req. | [forum](https://forums.developer.nvidia.com/t/dual-dgx-spark-deepseek-v4-flash-0731-dspark-1-76m-token-kv-pool-at-400k-context-40-tok-s-single-stream-70-at-4-concurrent/380985) |
| Nemotron 3.5 Super 120B (chez nous) | 28 à 32 tok/s (09/11/2026) | non mesuré en duo ; 51 tok/s sur **un** Spark chez NVIDIA, avec son brouillon | SPARK-DUO.md, AUDIT-NVIDIA.md |

Donc ~30 tok/s sans décodage spéculatif est **normal** pour ces modèles en duo. Leviers, du plus rentable au moins rentable :

1. **Décodage spéculatif** (`VLLM_SPEC_ARGS`) : coupé pour le premier test du duo, jamais remis. C'est ce qui sépare nos 28 tok/s des 51 tok/s de NVIDIA pour Nemotron. Remettre la ligne du profil (brouillon LiLiCorr pour Nemotron ; MTP 1 jeton pour Qwen3.8-Flash-Next, si l'image a le correctif vLLM requis), sur les deux Spark, puis mesurer.
2. **MTU 9000** (section 3.3) : ce que NVIDIA applique en direct. Vérifier avec `verifier-reseau.sh` (3.6).
3. **Mode sans Ray** (`DUO_BACKEND=mp`) : le mode par défaut de `eugr/spark-vllm-docker`, dont s'inspirent les guides NVIDIA multi-Spark. vLLM lance directement un processus sur chaque Spark (`--nnodes 2`), sans passer par Ray. Gain attendu : modeste et **non mesuré ici** ; l'image doit être la même des deux côtés. À tester ainsi :

```bash
# Les deux Spark : dans le .env (le même des deux côtés)
DUO_BACKEND=mp
# Spark 2, puis Spark 1
docker compose up -d --force-recreate ray-worker      # Spark 2
docker compose up -d --force-recreate vllm            # Spark 1
docker compose logs -f vllm                           # « Mode sans Ray », puis « Application startup complete »
```

En mode `mp`, le Spark 2 lance son propre `vllm serve --headless` avec **exactement** les mêmes arguments que le Spark 1 (même `.env`, même `.env.vllm`, mêmes dossiers de modèles). Retour arrière : `DUO_BACKEND=ray` (ou ligne supprimée) des deux côtés, puis les deux mêmes commandes.

**Mesurer avant/après** chaque changement, une seule chose à la fois, sur le Spark 1 : `./scripts/02-verifier-spark.sh` (ligne débit) ou le banc de charge (`docs/processus/plan-tests-charge.md`). Noter le tok/s à 1 requête et à 8 requêtes.

---

## Annexe : serveur annexe (mis de côté, non testé)

Idée initiale, mise en attente : sortir des Spark tout ce qui n'est pas le modèle (LiteLLM, Open WebUI, embeddings, bases, MCP, Caddy) vers une machine x86 ordinaire, pour rendre leur mémoire au modèle. **Rien de cette annexe n'a tourné.**

Ce que chaque service occupe sur le Spark 1 (ordre de grandeur, à confirmer avec `docker stats` et `free -g`) :

| Service | Mémoire | Peut partir ? |
|---|---|---|
| Embeddings + reranker (TEI) | ~10 Go réservés + 2–4 Go de processus | Oui : sur le serveur, TEI sur CPU |
| Open WebUI | 1–2 Go | Oui |
| LiteLLM + Postgres | 1–2 Go | Oui |
| Qdrant, MCP docs, Caddy | < 1 Go chacun | Oui |
| Bureau graphique d'Ubuntu (DGX OS) | 1–3 Go | Le désactiver : `sudo systemctl set-default multi-user.target` puis redémarrer |
| vLLM | le reste | Non : c'est le modèle |

Gain attendu : 15 à 20 Go rendus au modèle sur le Spark 1.

**Le serveur :** une machine x86 Linux avec Docker, sans GPU, 16 Go de RAM et 4 cœurs (les embeddings sur CPU ralentissent l'indexation, pas la recherche).

Mise en place :
1. **Sur le serveur :** cloner le projet, `./scripts/preparer-env-spark.sh <nom-du-serveur> <dossier-de-données>`, puis dans son `.env` :
   ```bash
   COMPOSE_FILE=docker-compose.yml:docker-compose.serveur.yml
   VLLM_API_BASE=http://spark1.lan:8000/v1   # le Spark 1 (seul ou tête du duo)
   VLLM_API_KEY=<la même clé que sur le Spark 1>
   ```
2. **Copier les embeddings** (`bge-m3`, `bge-reranker-v2-m3`) depuis `WS_DIR/models` du Spark 1.
3. **Reprendre les données** : arrêter la pile du Spark 1, copier `postgres/`, `open-webui/`, `qdrant/` et `docs-internes/` de son `WS_DIR` vers celui du serveur, puis relancer l'indexation.
4. **Démarrer le serveur :** `docker compose up -d` (le service `vllm` n'y est jamais lancé).
5. **Sur le Spark 1 :** `VLLM_ECOUTE=0.0.0.0` dans le `.env` (inutile en duo), puis ne démarrer que le modèle : `docker compose down && docker compose up -d vllm`. Monter `VLLM_GPU_UTIL` par paliers. Pare-feu : `sudo ufw allow from <ip-du-serveur> to any port 8000 proto tcp`.
6. **Postes :** ils visent désormais le serveur ; distribuer le nouveau certificat de Caddy (section 8 du GUIDE) et relancer `installer-opencode.sh --serveur https://<serveur> …`.

```
Postes ──HTTPS──> Serveur annexe : Caddy, LiteLLM, Postgres, Open WebUI, Qdrant, MCP, TEI (CPU)
                        │  http://spark1:8000 + VLLM_API_KEY
                        ▼
                  Spark 1 : vLLM (tête Ray) ══ câble QSFP ══ Spark 2 : Ray worker
```
