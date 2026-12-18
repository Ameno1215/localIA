# Two DGX Sparks linked by the cable (duo)

> ✅ **Validated on 09/11/2026 on both Sparks** (Spark 1 `spark-4c7c`, Spark 2 `spark-19e5`), without an annex server:
> - Ray sees 2 GPUs, NCCL goes through the cable over RDMA (`NET/IB : Using [0]rocep1s0f0`);
> - **Nemotron 3.5 Super 120B**: the 5 tests of `02-verifier-spark.sh` OK, 32 tok/s for one request, 34 GiB of KV cache per Spark;
> - **Qwen3.8-Flash-Next NVFP4** (profile `qwen3.8-flash-next-nvfp4-duo`): starts, 21.5 GiB of KV cache per Spark. Quality and throughput tests to finish.

> Note: the startup scripts print some messages in French (for example `Attente du Spark 2…` = "Waiting for Spark 2…" and `Cluster prêt : 2 GPU` = "Cluster ready: 2 GPU"). They are quoted as printed.

What runs where:

```
Workstations ──HTTPS──> Spark 1: Caddy, Open WebUI, LiteLLM, Postgres, Qdrant, MCP, TEI (embeddings + reranker)
                               + vLLM (Ray head, half of the model)
                                  ║ QSFP cable, 192.168.100.10 ⇄ 192.168.100.11
                        Spark 2: ray-worker (other half of the model), nothing else
```

An annex server to offload Spark 1 remains possible later (appendix at the end of this document), but it is not necessary.

## 1. Why the duo

| | One model across both Sparks (this document) | One full model on each Spark |
|---|---|---|
| Model size | up to ~150 GB of weights, the other services staying on Spark 1 | ~85 GB max, as today |
| Single-request speed | close to a single Spark: each layer exchanges data over the cable | that of a single Spark |
| Parallel requests | like one Spark, with more room for context | **twice as many** |
| Cable | essential | unnecessary |
| Setup | Ray, NCCL, network: this document | uncomment the 2nd `qwen-local` entry of `config/litellm.yaml` |

The duo is for **fitting a more capable model**, not for going faster.

## 2. Two folders: the duo next to the "1 Spark" installation

We do not switch branches in the folder that works: we clone the repository a second time, on the `spark-duo` branch. The two folders share the **same data** (models, accounts, keys, indexes), but **only one runs at a time**.

| | Spark 1 | Spark 2 |
|---|---|---|
| Service account | `admin_spark4c7c` | `admin_spark19e5` (another Spark: `whoami`) |
| IP on the team network | `192.168.8.106` | `192.168.8.194` |
| **IP on the cable** (those in the `.env`) | `192.168.100.10` and `192.168.101.10` | `192.168.100.11` and `192.168.101.11` |
| 1-Spark folder (do not touch) | `/home/admin_spark4c7c/data/ws/ia-locale` | (none) |
| Duo folder | `/home/admin_spark4c7c/data/ws/ia-locale-duo` | `/home/admin_spark19e5/data/ws/ia-locale-duo` |
| Data (`WS_DIR`) | `/home/admin_spark4c7c/data/ws` (**the same** for both folders) | `/home/admin_spark19e5/data/ws` |

**Why two folders do not get in each other's way.** Docker Compose names the project after the folder: `ia-locale` and `ia-locale-duo` have separate containers, and a `docker compose down` in one does not stop the other. But they publish the same ports and write to the same databases: **stop one before starting the other** (two Postgres instances on the same folder would corrupt it). The data is in `WS_DIR`, not in the project folder: Open WebUI accounts, LiteLLM keys, indexes and Caddy certificate are found again as they were.

**What differs**: only `.env` and `.env.vllm` (not tracked by git).

| Setting | 1-Spark folder | Duo folder, Spark 1 | Duo folder, Spark 2 |
|---|---|---|---|
| Branch | `spark` | `spark-duo` | `spark-duo` |
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.spark.yml` | `docker-compose.yml:docker-compose.spark.yml:docker-compose.spark-duo.yml` | `docker-compose.spark-worker.yml` |
| `WS_DIR` | `/home/admin_spark4c7c/data/ws` | the same (**absolute path**) | `/home/admin_spark19e5/data/ws` |
| `VLLM_IMAGE` | the profile's | **an image with Ray**: `eugr/spark-vllm:nightly-20261015` | the same |
| `VLLM_GPU_UTIL` | the profile's (0.74) | **0.68** (section 8) | the same |
| `VLLM_API_KEY` | empty | a key (`openssl rand -hex 16`) | the same |
| `DUO_*` | absent | filled in (section 3.5) | **identical** to Spark 1 |
| Secrets (`LITELLM_MASTER_KEY`, `POSTGRES_PASSWORD`, `WEBUI_SECRET_KEY`, `MCP_TOKEN`), `SPARK_HOSTNAME` | yours | **identical** | no effect |

⚠ **`vllm/vllm-openai` (the official image) does not contain Ray**: the duo then stops at "Ray absent de l'image" ("Ray missing from the image", or `ray: command not found`). Keep `eugr/spark-vllm`, or any image that provides the `ray` command.

## 3. Plug in and configure the cable (both Sparks)

### 3.1 One cable is enough

Each Spark has a ConnectX-7 card with two QSFP ports. The card caps at ~200 Gb/s in total, whatever the number of cables: **a single cable**, plugged into the **same port on both sides** (the interface names are then identical, and a single `.env` serves both).

### 3.2 Identify the interfaces (each Spark)

```bash
ibdev2netdev
```

Output on our Sparks (cable on the first port):

```
rocep1s0f0 port 1 ==> enp1s0f0np0 (Up)
rocep1s0f1 port 1 ==> enp1s0f1np1 (Down)
roceP2p1s0f0 port 1 ==> enP2p1s0f0np0 (Up)
roceP2p1s0f1 port 1 ==> enP2p1s0f1np1 (Down)
```

The plugged port appears **twice** as `(Up)`: the card is linked to the processor by two PCIe links, each with its own interface. On the left the RDMA card (`DUO_HCA`), on the right the network interface (`DUO_INTERFACE`, netplan). No `(Up)` line: cable not fully inserted or wrong type (a direct QSFP cable, 200 Gb/s, is required).

### 3.3 Fixed addresses on the cable (each Spark)

Two small private networks, **separate from the team network** (`192.168.8.x`). The `/24` means "the 254 addresses `192.168.100.1` to `.254` are reachable directly over this cable".

Spark 1:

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

Spark 2: the same file with `192.168.100.11/24` and `192.168.101.11/24`.

`mtu: 9000` ("jumbo" frames): the value that the NVIDIA guide ([Connect multiple Sparks](https://build.nvidia.com/spark/connect-multiple-sparks/advance), `--topology direct --mtu 9000`) and `eugr/spark-vllm-docker` apply for two directly linked Sparks. Without it, the interface stays at 1500 and RoCE sends 1024-byte packets instead of 4096. **Both Sparks must have the same MTU.** `netplan apply` cuts the cable for a few seconds: do it with the duo stopped.

Check on each Spark: `ip -br addr | grep 192.168.10` shows both addresses, interfaces `UP`.

### 3.4 Test the link (from Spark 1)

```bash
ping -c3 192.168.100.11
ping -c3 192.168.101.11
ssh admin_spark19e5@192.168.100.11 hostname     # will be used for the copies
```

Jumbo pings (MTU 9000 on both sides): `ping -c3 -M do -s 8972 192.168.100.11` and `ping -c3 -M do -s 8972 192.168.101.11`.

### 3.6 Check the cable and its RDMA throughput

On **each** Spark (read-only): `(Up)` interfaces, IP, MTU 9000, RDMA MTU 4096, GID index, subnets, firewall.

```bash
./scripts/spark-duo/verifier-reseau.sh 192.168.100.11 192.168.101.11   # on Spark 1 (Spark 2's IP)
./scripts/spark-duo/verifier-reseau.sh 192.168.100.10 192.168.101.10   # on Spark 2 (Spark 1's IP)
```

Real RDMA throughput, **both halves at the same time** (`perftest` package, duo stopped). Each half goes through its own PCIe link and caps at ~100 Gb/s: both are needed to reach the cable's ~200 Gb/s.

```bash
# Spark 2 (server), both at the same time
ib_write_bw -d rocep1s0f0   -p 18515 -q 4 -R --report_gbits &
ib_write_bw -d roceP2p1s0f0 -p 18516 -q 4 -R --report_gbits &
wait

# Spark 1 (client)
ib_write_bw -d rocep1s0f0   -p 18515 -q 4 -R --report_gbits 192.168.100.11 &
ib_write_bw -d roceP2p1s0f0 -p 18516 -q 4 -R --report_gbits 192.168.101.11 &
wait
```

Expected: ~95 to 110 Gb/s per half (`BW average` column), so ~190 to 200 Gb/s in total. Clearly less on one half: MTU, cable, or a port of another speed (`ibv_devinfo -v -d rocep1s0f0 | grep active_speed`). Latency: `ib_write_lat -d rocep1s0f0 -R` / `ib_write_lat -d rocep1s0f0 -R 192.168.100.11`, ~1.5 µs expected.

### 3.5 `.env` values (Spark 1, then copied to Spark 2)

```bash
DUO_INTERFACE=enp1s0f0np0                  # first (Up) interface: Ray, Gloo, NCCL bootstrap
DUO_HCA=rocep1s0f0,roceP2p1s0f0            # both (Up) RDMA cards: NCCL spreads the traffic over both
DUO_IP_TETE=192.168.100.10                 # ⚠ CABLE IP, not 192.168.8.106
DUO_IP_WORKER=192.168.100.11               # ⚠ CABLE IP, not 192.168.8.194
DUO_NCCL_DEBUG=INFO                        # first test: shows whether NCCL goes through the cable; WARN afterwards
```

With the team network IP in `DUO_IP_TETE`, Spark 1 prints `Local node IP: 192.168.8.106` and waits for Spark 2 indefinitely (the firewall blocks, and the traffic would not go through the cable).

NCCL uses GID index 3 (RoCE v2 over IPv4, the GB10's value). Check: `show_gids | grep 192.168.100` shows `v2` at index 3; otherwise, put the right index in `DUO_GID_INDEX`.

## 4. Firewall (both Sparks)

In duo mode, vLLM and Ray are on the host network, and **Ray has no authentication**: anyone who reaches its port can execute code. We allow everything on the cable, and nothing but the necessary from the team network. Allow SSH **before** enabling, otherwise you lose the session.

Both Sparks:

```bash
sudo ufw allow ssh
sudo ufw allow in on enp1s0f0np0           # the cable, 1st half
sudo ufw allow in on enP2p1s0f0np0         # the cable, 2nd half
```

Spark 1 only (LiteLLM and the MCP, in Docker, reach vLLM on the host):

```bash
sudo ufw allow from 172.16.0.0/12 to any port 8000 proto tcp
```

Then both Sparks:

```bash
sudo ufw default deny incoming && sudo ufw enable
sudo ufw status
```

Open WebUI (8443) and the API (443) remain reachable: Docker itself opens the ports it publishes. The web panel (port 7000) only listens on `127.0.0.1`, so it is not concerned. `VLLM_API_KEY` remains mandatory: vLLM refuses any `/v1` request without the key (LiteLLM and the indexing receive it automatically).

## 5. Prepare the folders

### 5.1 Spark 1: the duo folder

The current installation can keep running during this step.

```bash
cd /home/admin_spark4c7c/data/ws
git clone -b spark-duo https://github.com/Ameno1215/localIA.git ia-locale-duo
cd ia-locale-duo
cp ../ia-locale/.env ../ia-locale/.env.vllm .
chmod 600 .env
nano .env
```

In this `.env`, set (the "Duo" block is at the bottom of `.env.spark.example`):

```bash
WS_DIR=/home/admin_spark4c7c/data/ws
COMPOSE_FILE=docker-compose.yml:docker-compose.spark.yml:docker-compose.spark-duo.yml
VLLM_IMAGE=eugr/spark-vllm:nightly-20261015
VLLM_GPU_UTIL=0.68
VLLM_SPEC_ARGS=                            # first test without speculative decoding; put it back once the duo is validated
VLLM_API_KEY=<result of: openssl rand -hex 16>
# + the DUO_* block from section 3.5
```

Check: `docker compose config --services` lists `vllm`, `litellm`, `open-webui`, `caddy`…

### 5.2 Permissions on `WS_DIR` (Spark 1)

`modeles.py telecharger` runs under the service account: `models/` must belong to it, otherwise the download fails (`Permission denied: '/work/models/…'`). Give the account only the folders filled by hand:

```bash
cd /home/admin_spark4c7c/data/ws
sudo chown -R admin_spark4c7c: models loras docs-internes
```

**Never** `chown -R` on all of `WS_DIR`: `postgres/` must stay owned by user 70 (otherwise the database no longer starts); `cache`, `caddy`, `open-webui`, `qdrant` are managed by the containers.

### 5.3 Spark 2: the duo folder

As `admin_spark19e5` (member of the `docker` group):

```bash
mkdir -p ~/data/ws/{models,loras,cache/vllm,cache/flashinfer,cache/triton}
cd ~/data/ws
git clone -b spark-duo https://github.com/Ameno1215/localIA.git ia-locale-duo
```

These folders are created by hand because the `ray-worker` container mounts them: without them, Docker would create them under root.

### 5.4 Copy configuration and models over the cable (from Spark 1)

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
rsync -a --info=progress2 /home/admin_spark4c7c/data/ws/models/ admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/models/
```

The whole `models` folder is copied on purpose: a profile can use several folders (model + speculative decoding draft). Over the cable: Nemotron + draft (~80 GB) and Qwen3.8-Flash-Next (~133 GB) each take a few minutes. Run the `rsync` **after** the downloads finish.

### 5.5 Spark 2: restore its two lines

The copied `.env` carries Spark 1's values: **redo this after every copy**.

```bash
cd ~/data/ws/ia-locale-duo
sed -i 's|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.spark-worker.yml|; s|^WS_DIR=.*|WS_DIR=/home/admin_spark19e5/data/ws|' .env
grep -E "^(COMPOSE_FILE|WS_DIR|VLLM_IMAGE|VLLM_MODEL|DUO_IP)" .env
docker compose config --services           # must show only: ray-worker
docker compose pull
```

On Spark 2, only these matter: the **model folder name** (identical thanks to the `rsync`) and `WS_DIR`. Inside the containers, the models are always seen under `/models/…`.

## 6. Start (switchover)

The service is down while the model loads (2 to 4 minutes).

```bash
# Spark 1: stop the 1-Spark installation (and the web panel if it is running: Ctrl+C in its terminal)
cd /home/admin_spark4c7c/data/ws/ia-locale && docker compose down

# Spark 2
cd ~/data/ws/ia-locale-duo && docker compose up -d

# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && docker compose up -d
docker compose logs -f vllm
```

Expected in the logs, in order:

1. `Local node IP: 192.168.100.10` (otherwise: `DUO_IP_TETE`, section 3.5);
2. `Attente du Spark 2…` ("Waiting for Spark 2…") for a few seconds, then `Cluster prêt : 2 GPU` ("Cluster ready: 2 GPU");
3. with `DUO_NCCL_DEBUG=INFO`, a line `NET/IB : Using [0]rocep1s0f0:1/RoCE [1]roceP2p1s0f0:1/RoCE` (**both** halves: with `[0]` alone, NCCL only uses half of the cable) and `via NET/IB` lines: NCCL goes through the cable over RDMA. `NET/Socket` would mean TCP: it works, but much slower (check `DUO_HCA`). To extract these lines: `docker compose logs vllm | grep -E "NET/IB|NET/Socket|via NET"`;
4. `Available KV cache memory: … GiB` (the room for context, per Spark);
5. `Application startup complete`: **it is ready**. Ctrl+C only exits the logs.

If a `Traceback` is followed again by `Attente du Spark 2…`, vLLM crashed and is restarting: see section 9.

Checks (Spark 1, duo folder):

```bash
docker compose exec vllm ray status        # 2 nodes, 2.0 GPU
./scripts/02-verifier-spark.sh             # 5 [OK] lines: chat, tool, throughput, embeddings, reranker
docker compose logs vllm | grep -E "KV cache size|Maximum concurrency"
```

Then a question in Open WebUI (`https://<SPARK_HOSTNAME>:8443`). `nvidia-smi` on Spark 2 during the answer: the GPU is working.

Once validated, put `DUO_NCCL_DEBUG=WARN` back (shorter logs) on both Sparks.

## 7. Change model

Example with Qwen3.8-Flash-Next (already downloaded and copied to Spark 2, section 5.4).

Spark 1:

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
git pull
./scripts/modeles.py utiliser qwen3.8-flash-next-nvfp4-duo --sans-redemarrer
grep -E "^(VLLM_MODEL|VLLM_IMAGE|VLLM_GPU_UTIL)=" .env    # image with Ray, 0.68
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
```

Spark 2: restore its two lines (section 5.5), then:

```bash
docker compose pull && docker compose up -d --force-recreate
```

Spark 1:

```bash
docker compose pull vllm && docker compose up -d --force-recreate vllm
docker compose logs -f vllm
./scripts/modeles.py confirmer     # waits for vLLM, records the active profile (history, metrics), runs the fixed evaluation
```

**A new model**: `./scripts/modeles.py telecharger <profile>` on Spark 1, then the `rsync` of section 5.4. To write a duo profile, start from `config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env`: image with Ray, `VLLM_GPU_UTIL=0.68`. The switch to two GPUs (`--tensor-parallel-size 2`) is added by `scripts/spark-duo/tete.sh`, not by the profile.

### Logs and metrics in duo mode

Everything is on Spark 1 (see GUIDE.md, "Comparing models"): Prometheus reads vLLM there (on the host) and, over the cable,
Spark 2's `gpu-exporter` and `node-exporter` (launched by `docker-compose.spark-worker.yml`, ports 9835 and 9100,
allowed by the cable's ufw rule, blocked on the team network). Their address comes from `DUO_IP_WORKER`:
`./scripts/modeles.py confirmer` (or `utiliser`) writes the target. Check: `curl -s 192.168.100.11:9835/metrics | head` from Spark 1.

## 8. Memory and context window

- **Each Spark carries half of the weights and half of the KV cache** (the context). Each layer is cut in two: for each token, half of its cache is on Spark 1 and the other half on Spark 2. The context does not go "where there is room".
- **`VLLM_GPU_UTIL` is a per-Spark budget, the same for both.** At startup, vLLM refuses to start if this budget exceeds the free memory of either Spark (`Free memory on device … is less than desired GPU memory utilization`).
- **Spark 1 decides**: it also carries Open WebUI, the RAG, Postgres and the Ray head. Measured: 86 to 89 GiB free out of 121.7, versus 110 on Spark 2. Hence **0.68** (≈ 83 GiB), instead of 0.74 in 1-Spark mode. Since each Spark only carries half of the weights, this is more than enough.

Measurements of 09/11/2026, at 0.68, per Spark:

| Model | Weights + non-PyTorch memory | KV cache (context) |
|---|---|---|
| Nemotron 3.5 Super 120B NVFP4 | 44 GiB | 34 GiB |
| Qwen3.8-Flash-Next NVFP4 | 59 GiB | 21.5 GiB |

To gain room: move TEI (embeddings + reranker) and Qdrant to Spark 2 (the free memory balances out, and `VLLM_GPU_UTIL` can go up on both), or switch the KV cache to fp8 (`--kv-cache-dtype fp8`, about twice as much context, to test for quality).

## 9. Troubleshooting

| Symptom | Cause and solution |
|---|---|
| `Attente du Spark 2…` never ends, and `Local node IP: 192.168.8.x` | `DUO_IP_TETE` / `DUO_IP_WORKER` set to the team network IPs: put the cable ones (3.5) in the `.env` of **both** Sparks, then restart (Spark 2 first) |
| `Attente du Spark 2…` never ends, cable IP correct | On Spark 2: `docker compose logs --tail 50 ray-worker`. Check `COMPOSE_FILE` and `WS_DIR` (5.5), the firewall (section 4), `ping 192.168.100.10` |
| `Ray absent de l'image` or `ray: command not found` | Image without Ray (`vllm/vllm-openai`): `VLLM_IMAGE=eugr/spark-vllm:nightly-20261015` on both Sparks |
| `Free memory on device cuda:0 (… GiB) on startup is less than desired GPU memory utilization` | First drop the disk cache (left by a big download or an `rsync`) on both Sparks: `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'`. If the figure does not move: lower `VLLM_GPU_UTIL` below "free GiB ÷ 121.7" (0.68 for 86 GiB) on both Sparks |
| `NET/Socket` instead of `NET/IB` in the logs | Wrong `DUO_HCA` or `/dev/infiniband` missing: `ibdev2netdev` (3.2) |
| `NET/IB : Using [0]rocep1s0f0` without `[1]roceP2p1s0f0` | NCCL only uses one half of the cable (~100 Gb/s): `DUO_HCA` must list both cards, and each half must have its IP (3.3, 3.6) |
| Throughput lower than expected | Section 11: speculative decoding, MTU 9000, no-Ray mode |
| `DUO_BACKEND=mp`: the head waits forever | Does Spark 2's `ray-worker` container have `DUO_BACKEND=mp`? `docker compose logs --tail 50 ray-worker` on Spark 2; same `.env` and `.env.vllm` on both sides (5.5) |
| `modeles.py telecharger`: `Permission denied: '/work/models/…'` | `models/` belongs to root: section 5.2 |
| `-bash: c2: No such file or directory` (or any `<…>`) | A command example was pasted without replacing `<…>` |

## 10. Go back to the 1-Spark installation

At any time, nothing was changed in the old folder:

```bash
# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && docker compose down
# Spark 2
cd ~/data/ws/ia-locale-duo && docker compose down
# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale && docker compose up -d
```

During the duo, run **all** commands (`docker compose …`, `./scripts/…`, the web panel) from the duo folder: run from the old folder, they would act on the 1-Spark installation.

## 11. Speed: what to expect and how to improve it

**The duo does not make a request faster than a single Spark** (section 1). For each token, each layer exchanges small messages over the cable: it is the link's *latency* that costs, not its throughput. The gains are mostly in model size and parallel requests.

Orders of magnitude, 1 request, 2 Sparks in TP2 (public measurements, NVIDIA forum, October-November 2026):

| Model | Without speculative decoding | With | Source |
|---|---|---|---|
| Qwen3.8-Flash-Next NVFP4 | ~22 to 30 tok/s (1 req.), ~140 tok/s cumulative at 8 req. | ~31 tok/s (MTP 1 token), 45.7 tok/s announced by the MiaAI-Lab recipe | [recipe and 2-Spark measurements](https://forums.developer.nvidia.com/t/qwen3-8-flash-next-nvfp4-on-2x-dgx-spark-recipe-benchmarks-and-the-patch-it-needs-to-load/382634) |
| DeepSeek-V4-Flash | | ~40 tok/s (DSpark, 5 tokens), ~67 tok/s cumulative at 4 req. | [forum](https://forums.developer.nvidia.com/t/dual-dgx-spark-deepseek-v4-flash-0731-dspark-1-76m-token-kv-pool-at-400k-context-40-tok-s-single-stream-70-at-4-concurrent/380985) |
| Nemotron 3.5 Super 120B (ours) | 28 to 32 tok/s (09/11/2026) | not measured in duo; 51 tok/s on **one** Spark at NVIDIA, with its draft | SPARK-DUO.md, AUDIT-NVIDIA.md |

So ~30 tok/s without speculative decoding is **normal** for these models in duo mode. Levers, from most to least rewarding:

1. **Speculative decoding** (`VLLM_SPEC_ARGS`): turned off for the first duo test, never put back. This is what separates our 28 tok/s from NVIDIA's 51 tok/s for Nemotron. Put the profile's line back (LiLiCorr draft for Nemotron; MTP 1 token for Qwen3.8-Flash-Next, if the image has the required vLLM fix), on both Sparks, then measure.
2. **MTU 9000** (section 3.3): what NVIDIA applies for a direct link. Check with `verifier-reseau.sh` (3.6).
3. **No-Ray mode** (`DUO_BACKEND=mp`): the default mode of `eugr/spark-vllm-docker`, which the NVIDIA multi-Spark guides draw on. vLLM directly launches a process on each Spark (`--nnodes 2`), without going through Ray. Expected gain: modest and **not measured here**; the image must be the same on both sides. To test as follows:

```bash
# Both Sparks: in the .env (the same on both sides)
DUO_BACKEND=mp
# Spark 2, then Spark 1
docker compose up -d --force-recreate ray-worker      # Spark 2
docker compose up -d --force-recreate vllm            # Spark 1
docker compose logs -f vllm                           # "Mode sans Ray" (no-Ray mode), then "Application startup complete"
```

In `mp` mode, Spark 2 launches its own `vllm serve --headless` with **exactly** the same arguments as Spark 1 (same `.env`, same `.env.vllm`, same model folders). Rollback: `DUO_BACKEND=ray` (or delete the line) on both sides, then the same two commands.

**Measure before/after** each change, one thing at a time, on Spark 1: `./scripts/02-verifier-spark.sh` (throughput line) or the load bench (`docs/processus/plan-tests-charge.md`). Note the tok/s at 1 request and at 8 requests.

---

## Appendix: annex server (set aside, untested)

Initial idea, put on hold: move everything that is not the model (LiteLLM, Open WebUI, embeddings, databases, MCP, Caddy) off the Sparks to an ordinary x86 machine, to give their memory back to the model. **Nothing in this appendix has run.**

What each service takes on Spark 1 (order of magnitude, to confirm with `docker stats` and `free -g`):

| Service | Memory | Can it leave? |
|---|---|---|
| Embeddings + reranker (TEI) | ~10 GB reserved + 2–4 GB of processes | Yes: on the server, TEI on CPU |
| Open WebUI | 1–2 GB | Yes |
| LiteLLM + Postgres | 1–2 GB | Yes |
| Qdrant, MCP docs, Caddy | < 1 GB each | Yes |
| Ubuntu's graphical desktop (DGX OS) | 1–3 GB | Disable it: `sudo systemctl set-default multi-user.target` then reboot |
| vLLM | the rest | No: it is the model |

Expected gain: 15 to 20 GB given back to the model on Spark 1.

**The server:** an ordinary x86 Linux machine with Docker, no GPU, 16 GB of RAM and 4 cores (embeddings on CPU slow down indexing, not search).

Setup:
1. **On the server:** clone the project, `./scripts/preparer-env-spark.sh <server-name> <data-folder>`, then in its `.env`:
   ```bash
   COMPOSE_FILE=docker-compose.yml:docker-compose.serveur.yml
   VLLM_API_BASE=http://spark1.lan:8000/v1   # Spark 1 (alone or duo head)
   VLLM_API_KEY=<the same key as on Spark 1>
   ```
2. **Copy the embeddings** (`bge-m3`, `bge-reranker-v2-m3`) from Spark 1's `WS_DIR/models`.
3. **Take over the data**: stop Spark 1's stack, copy `postgres/`, `open-webui/`, `qdrant/` and `docs-internes/` from its `WS_DIR` to the server's, then rerun the indexing.
4. **Start the server:** `docker compose up -d` (the `vllm` service is never launched there).
5. **On Spark 1:** `VLLM_ECOUTE=0.0.0.0` in the `.env` (unnecessary in duo mode), then start only the model: `docker compose down && docker compose up -d vllm`. Raise `VLLM_GPU_UTIL` in steps. Firewall: `sudo ufw allow from <server-ip> to any port 8000 proto tcp`.
6. **Workstations:** they now target the server; distribute Caddy's new certificate (section 8 of the GUIDE) and rerun `installer-opencode.sh --serveur https://<server> …`.

```
Workstations ──HTTPS──> Annex server: Caddy, LiteLLM, Postgres, Open WebUI, Qdrant, MCP, TEI (CPU)
                              │  http://spark1:8000 + VLLM_API_KEY
                              ▼
                        Spark 1: vLLM (Ray head) ══ QSFP cable ══ Spark 2: Ray worker
```
