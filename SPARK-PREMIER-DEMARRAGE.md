# First startup on the DGX Spark

This file is enough to test the `spark` branch from zero to "it answers". Details of how it works are in [GUIDE.md](GUIDE.md) (section 8), the gap with the NVIDIA tutorials in [AUDIT-NVIDIA.md](AUDIT-NVIDIA.md).

**Honest status:** nothing below has been run on a Spark. The Compose files, scripts and profiles were verified on a PC (configuration rendering, script tests), not the real startup of the containers. The first startup is the real test.

## 0. Before you start

- DGX OS with Docker, and the account that runs the stack in the `docker` group (`groups | grep docker`). This group gives access equivalent to root: reserve it for the service account.
- Driver: `nvidia-smi` must answer. The NVIDIA recipes were validated with a 580.x driver and CUDA 13.x.
- Docker is already installed and configured on the Spark (storage in `/home/admin_spark4c7c/data/docker`): **nothing to install**. Only check `docker info --format '{{.DockerRootDir}}'`.
- Disk space: count **150 GB free** for the default startup (Nemotron Super 76 GB with its draft, embeddings and reranker 5 GB, Docker images ~30 GB), and **300 GB** if you want to keep other models alongside.
- Internet for the first launch (models and images). After that everything can run offline.
- A DNS name or an IP address that the team's workstations can reach (`spark1.lan` in the examples).

### Where the files go

The project separates **configuration** from **container data**. With the `/home/admin_spark4c7c/data/` layout:

| Folder | Content | Set by |
|---|---|---|
| `/home/admin_spark4c7c/data/ws/ia-locale` | The cloned project (git): Docker Compose files, `config/`, scripts, `.env` | The `git clone` of step 1 |
| `/home/admin_spark4c7c/data/ws` (the rest) | The **data**: models (`models/`), compilation caches, Postgres and Qdrant databases, Open WebUI accounts, certificates, standards documents | `WS_DIR` in the `.env` (step 3) |
| `/home/admin_spark4c7c/data/docker` | Docker's own storage (images, layers, containers) | Already configured on the Spark |

Everything is under `/home/admin_spark4c7c/data/ws`: the project in `ia-locale/`, the data next to it (`models/`, `postgres/`, `qdrant/`…). Nothing is stored in hidden "Docker volumes": everything persistent is a folder of `WS_DIR`, so it is easy to back up or move.

## 1. Copy the project to the Spark

The repository is on GitHub (`git@github.com:Ameno1215/localIA.git`, `spark` branch). On the Spark, with the service account:
```bash
git clone -b spark git@github.com:Ameno1215/localIA.git /home/admin_spark4c7c/data/ws/ia-locale
cd /home/admin_spark4c7c/data/ws/ia-locale
```
If the repository is private, the Spark must have an SSH key authorized on GitHub (otherwise `Permission denied (publickey)`).

The service account must be able to write in `/home/admin_spark4c7c/data/ws`: otherwise, an administrator runs once `sudo mkdir -p /home/admin_spark4c7c/data/ws && sudo chown <account> /home/admin_spark4c7c/data/ws`.

Without access to GitHub: `git bundle create ~/ia-locale-spark.bundle spark` on the PC, copy the file (`scp`), then `git clone -b spark ia-locale-spark.bundle /home/admin_spark4c7c/data/ws/ia-locale` on the Spark.

**The standards PDFs are not in git** (ISO and GlobalPlatform licenses). Copy them to the data folder, otherwise the search in the standards will stay empty:
```bash
# On the PC:
rsync -av docs-internes/ user@spark1.lan:/home/admin_spark4c7c/data/ws/docs-internes/
```

## 2. Check the Spark

```bash
./scripts/00-prerequis.sh      # on the Spark: only checks, installs nothing, no sudo
```
It checks the driver, Docker (without sudo), `docker compose` and Python, prints the driver version and the location of the Docker storage, then prepares the `hf` download tool in `.venv`. If Python lacks the `venv` module, this is not blocking: downloads then go through a Python container. It touches neither the driver, nor Docker, nor the NVIDIA Container Toolkit.

## 3. Create the `.env`

```bash
./scripts/preparer-env-spark.sh spark1.lan /home/admin_spark4c7c/data/ws      # your DNS name or IP address, then the data folder
```
It copies `.env.spark.example`, generates the secrets (the LiteLLM master key does start with `sk-`), sets the server name and `WS_DIR`, then **creates the data subfolders** under your name (this matters: if Docker created them, they would belong to `root` and the model download would fail). It never replaces an existing `.env`. The team token for the standards is `MCP_TOKEN` (to give to the developers).

The cloned project (`/home/admin_spark4c7c/data/ws/ia-locale`) sits next to the data, in the same folder: this is intentional, the two do not get mixed.

## 4. Download the models (≈ 82 GB)

```bash
./scripts/01-telecharger-modeles.sh --spark
```
Embeddings (`bge-m3`), reranker and the default model **Nemotron 3.5 Super VL 120B** (NVFP4, 75 GB, plus its 1.3 GB LiLiCorr draft for speculative decoding), into `WS_DIR/models`. Count an hour or more depending on the connection. The models are public, no Hugging Face token is needed. The script refuses to start until the `.env` from step 3 exists.

## 5. Start

```bash
docker compose up -d
docker compose logs -f vllm        # Ctrl+C to leave the logs; vLLM keeps running
```
The `.env` contains `COMPOSE_FILE`, so `docker compose` uses the Spark configuration without any option.

- **First time: 15 to 30 minutes, sometimes more** (downloading images, loading the model's 75 GB, compiling kernels). Compilations are kept in `WS_DIR/cache/`, later startups are shorter.
- vLLM is ready when the logs show that the server is listening, and `docker compose ps` shows `vllm` as `healthy` (the health check waits up to 60 minutes).

## 6. Verify

```bash
./scripts/02-verifier-spark.sh
```
Expected: **5 `[OK]` lines** (chat, tool call, throughput, embeddings, reranker).

For throughput, NVIDIA measures **51 tok/s** for this model on Spark (one code request, with the LiLiCorr draft). The script measures one too, with prefill counted: slightly less is normal. Less than half, or incoherent text: see the table below.

## 7. Test Open WebUI and OpenCode (with the default model)

Once step 6 succeeds (5 `[OK]` lines), everything is ready for both tools, with Nemotron 3.5 Super VL: 120 B parameters, 12 B active per word, 262,144-token context. It also understands images (one per message). The client-side name stays `qwen-local`: it is a fixed name, not the real model.

**Open WebUI (the chat)**: from a browser on the network.
1. Open `https://<SPARK_HOSTNAME>:8443` (for a test without a name or certificate: `OPEN_WEBUI_HTTP=0.0.0.0` in `.env`, `docker compose up -d open-webui`, then `http://<spark-ip>:3000`). The browser warns about an unknown certificate (the certificate is internal): accept it for this test.
2. **Create the administrator account right away**: the first account created becomes admin, and the page is reachable from the whole network.
3. Choose the model **`qwen-local`** (it is Nemotron behind it). Ignore `normes`: it is the model trained on the standards, which does not exist yet (error if you choose it).
4. Ask a question. For the search in the standards, first copy the PDFs (step 1) and run the indexing below. The search tool is declared by default; otherwise, see section 6 of the GUIDE.

**OpenCode (the coding agent)**: from a developer's workstation, not on the Spark.
1. **On the Spark**, create a personal key. It is shown only once: copy it.
   ```bash
   ./scripts/creer-cle-utilisateur.sh first.last
   ```
2. **On the Spark**, retrieve the internal HTTPS certificate, to copy to the workstation:
   ```bash
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./spark-ca.crt
   ```
3. **On the workstation** (Node.js 20 or later, a copy of the repository, and a way to reach the Spark's name):
   ```bash
   ./scripts/installer-opencode.sh --serveur https://spark1.lan --contexte 262144 --mcp https://spark1.lan/mcp --jeton-mcp <MCP_TOKEN> --ca ./spark-ca.crt
   ```
   The script asks for the key from step 1 and checks that the server answers. `MCP_TOKEN` can be read in the Spark's `.env`.
4. Open a new terminal, then `cd your-project` and `opencode`.

**Index the standards and finish:**
```bash
docker compose exec mcp-docs python ingest.py       # indexes docs-internes/ (text, tables, images)
docker compose restart mcp-docs                     # so that the model sees the list of documents
```
- Control panel (listens only locally on the Spark): run `./scripts/panneau.sh` on the Spark, then from your workstation `ssh -L 7000:localhost:7000 user@spark1.lan` and open http://localhost:7000.

## 8. If something goes wrong

| What you see | Lead |
|---|---|
| `failed to fulfil mount request: open /usr/lib/aarch64-linux-gnu/libnvidia-….so…: no such file or directory` at `docker compose up` | Nothing to do with the project: the NVIDIA Container Toolkit's CDI specification (`/etc/cdi/nvidia.yaml` or `/var/run/cdi/nvidia.yaml`) lists files from an older driver version. An administrator regenerates it: `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml && sudo systemctl restart docker` (if the file is in `/var/run/cdi`, regenerate that one or `sudo systemctl restart nvidia-cdi-refresh`). Check: `docker run --rm --gpus all ubuntu nvidia-smi`, then `docker compose up -d` |
| `Free memory on device cuda:0 (92/121.69 GiB) on startup is less than desired GPU memory utilization` | The rest of the stack takes ~30 GiB of the unified memory. Lower `VLLM_GPU_UTIL` in `.env` (0.74 by default; a `.env` created before 23/10 contains 0.8), then `docker compose up -d vllm` |
| `vllm` restarts in a loop or stops | `docker compose logs --tail 100 vllm`. Memory: `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'` (unified memory, NVIDIA advice) |
| `vllm` stops during loading (memory) | Drop the disk cache (line above), stop any other program on the GPU, then `docker compose up -d vllm`. Otherwise, lower `VLLM_MAX_MODEL_LEN` to `131072` in `.env` |
| `unrecognized arguments` or unknown option at `vllm` startup | The image does not match the profile: check `VLLM_IMAGE=eugr/spark-vllm:nightly-20261015` in `.env` (the Nemotron profile needs it) |
| Very low throughput, incoherent text | Empty `VLLM_SPEC_ARGS=` in `.env` (LiLiCorr draft), then `docker compose up -d vllm` |
| Nemotron really does not start | Fall back to the lighter and faster model: `./scripts/modeles.py utiliser qwen3.6-35b-a3b-nvfp4` (NVIDIA NGC image) |
| With a Qwen profile (`nvcr.io/...` image): `compatibility mode is UNAVAILABLE` or `CUDA driver version is insufficient` | The NGC image targets a driver newer than the Spark's 580. In `.env`: `VLLM_IMAGE=vllm/vllm-openai:v0.30.0` and `--load-format fastsafetensors` instead of `--load-format safetensors` in `VLLM_EXTRA_ARGS` |
| Embeddings or reranker in error | `docker compose logs --tail 80 tei-embed tei-rerank` (they run under vLLM in "pooling" mode, not validated on Spark) |
| `[ECHEC] appel d'outil` (`[FAIL]` tool call) | The tool parser does not match the model: `VLLM_TOOL_PARSER` in `.env` |
| `Crée d'abord le .env du Spark` ("Create the Spark's .env first") although the `.env` exists, or `grep: .env: Permission denied` | The `.env` belongs to `root` (script run with `sudo`). `sudo chown $USER .env` in the project folder, then rerun the scripts **without** sudo |
| `Permission denied` when writing in the data folder (e.g. `/work/models/bge-reranker-v2-m3`) | The folder was created under `root` (`preparer-env-spark.sh` run with sudo, or Docker). `sudo chown -R $USER /home/admin_spark4c7c/data/ws/models` (or the folder concerned). ⚠ Never `chown -R` on all of `WS_DIR`: `postgres/`, `qdrant/`, `open-webui/` and `caddy/` belong to the containers' users (Postgres would no longer start), or rerun `preparer-env-spark.sh` on a deleted `.env` |
| Other | Section 9 of the GUIDE |

**To send me a problem:**
```bash
./scripts/diagnostic-spark.sh
```
It writes a `diagnostic-spark-….txt` file (GPU state, memory, containers, vLLM settings, latest logs). It does not contain the secrets, but read it again before sending it.

## 9. What is not validated (to watch)

1. Launching Nemotron Super in this Compose. NVIDIA validated the recipe on a 128 GB Spark with driver 580.159 and CUDA 13.0, alone, without the embeddings and the reranker that run alongside here (0.08 more of the memory).
2. The embeddings and the reranker served by vLLM on the GB10 chip (the configuration has never run on a Spark).
3. Caddy's internal HTTPS certificate with your server name.
4. The web panel, fixed for unified memory but never launched on a Spark.

## 10. Try other models (after the first success)

```bash
./scripts/modeles.py lister                              # profiles, weights downloaded or not, active model
./scripts/modeles.py utiliser bolt-74b-a9b-24gb          # downloads if needed, updates .env, restarts vLLM
./scripts/02-verifier-spark.sh                           # compares throughput with the NVIDIA table
```
Throughputs measured by NVIDIA (one request, code): Lightning 144, Qwen3.6-35B 124, Bolt 89, Super VL 51, Flash Next 38, Qwen3.8 27B 37 tok/s. The default Super VL is the most capable but not the fastest: the smaller ones answer faster, with less quality. Only one model is loaded at a time; changing model interrupts the service during loading (GUIDE, section 8). To go back to the default model: `./scripts/modeles.py utiliser nemotron-3.5-super-vl-120b-a12b-nvfp4`.

## 11. Stop or roll back

```bash
docker compose stop        # stops without losing anything
docker compose down        # removes the containers; the data (accounts, indexed documents) is kept
```
