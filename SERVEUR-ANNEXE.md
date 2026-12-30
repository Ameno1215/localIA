# Annex server: only vLLM on the Sparks

> ⚠ **Untested.** Nothing in this document has run yet. The Compose files were checked with `docker compose config`,
> and the copy of the history and Prometheus targets with a fake SSH. Validate step by step, with a way back at any
> time (section 11).

Goal: take everything that is not the model off the Sparks, so their memory goes to the KV cache (longer context,
more parallel requests, or a bigger model). the KV cache can then grow on both Sparks
(estimate: up to about **+20 GiB per Spark**; how to do it in section 7.5).

```
Workstations ──HTTPS──> Annex server (x86, no GPU): Caddy, LiteLLM, Postgres, Open WebUI, Qdrant, MCP docs,
                        TEI on CPU (embeddings + reranker), Prometheus, report, evaluation
                        │  http://IP_SPARK1:8000 + VLLM_API_KEY      ▲ metrics: IP_SPARK1/2 ports 9835, 9100
                        ▼                                            │
                  Spark 1: vLLM (Ray head) + exporters ══ QSFP cable ══ Spark 2: Ray worker + exporters
```

**Response speed.** Generation throughput does not change (it depends on the Spark's memory bandwidth, not on free
memory). The network adds less than a millisecond per request. The only thing that slows down is the **reranker**,
which today runs on the Spark's GPU (vLLM in pooling mode: TEI does not exist for ARM64) and moves to the server's
CPU. See section 8 to measure and tune it.

## 1. The server

- x86-64 Linux machine with Docker and the Compose plugin, **fixed IP** on the team network (`192.168.8.x`).
- 16 GB of RAM minimum (Open WebUI, Postgres, Qdrant, two TEI), 8 cores recommended (the CPU reranker uses them).
- Disk: the size of Spark 1's `WS_DIR` **without** `models/` and `cache/`, plus 25 GB (Prometheus, logs, embeddings).
- No GPU needed.
- **If port 443 is already taken** (for example by k3s's Traefik ingress), set `HTTPS_PORT=9443` in the server's
  `.env`: the API and the MCP are then on `https://<server>:9443` and nothing else on the machine has to change.
  Open WebUI stays on 8443. Workstations must then be reconfigured (section 9).

## 2. Settings

Example values: Spark 1 `192.168.8.106`, Spark 2 `192.168.8.194` (team network, **not** the cable),
server `<SERVER_IP>` and account `admin` (replace them).

| Where | Variable | Value |
|---|---|---|
| Spark 1 | `COMPOSE_FILE` | today's value **+** `:docker-compose.spark-annexe.yml` at the end |
| Spark 1 | `ANNEXE_SSH` | `admin@<SERVER_IP>`: copy of the history and Prometheus targets, evaluation launch |
| Spark 1 | `ANNEXE_DOSSIER` | project folder on the server, e.g. `/home/admin/data/ws/ia-locale-annexe` |
| Spark 1 | `IP_SPARK1`, `IP_SPARK2` | `192.168.8.106`, `192.168.8.194` |
| Spark 1 | `VLLM_GPU_UTIL_FIXE` | `0.68` for the duo profile (its KV cache is set by `--kv-cache-memory`, section 7.5); replaces each profile's value |
| Spark 1 and 2 | `VLLM_GPU_UTIL` | written by `modeles.py`, do not edit by hand |
| Server | `COMPOSE_FILE` | `docker-compose.yml:docker-compose.serveur.yml` |
| Server | `WS_DIR` | its data folder (absolute) |
| Server | `VLLM_API_BASE` | `http://192.168.8.106:8000/v1` |
| Server | `VLLM_API_KEY`, `LITELLM_MASTER_KEY`, `POSTGRES_PASSWORD`, `WEBUI_SECRET_KEY`, `MCP_TOKEN` | **identical** to Spark 1 (its `.env` is copied) |
| Server | `SPARK_HOSTNAME` | the name workstations use (section 9) |
| Server | `HTTPS_PORT` | port of the API and the MCP, default 443; `9443` if 443 is taken (section 1) |
| Server | `TEI_THREADS` | cores per TEI instance, default 4; half of the server's cores is a good start |

Spark 2 does not change (`docker-compose.spark-worker.yml`), except `VLLM_GPU_UTIL`, copied from Spark 1 as at
every model change.

## 3. Deployment order

Sections 4 to 6 are done **without stopping the service**. The cutover (section 7) lasts as long as copying the data
and reloading the model: allow 15 to 30 minutes.

1. Firewall on both Sparks: open it to the server (section 4).
2. SSH from Spark 1 to the server (section 5).
3. Server: project, `.env`, embeddings (section 6).
4. Cutover: backup, stop, copy the data, start the server then the Sparks (section 7).
5. Checks, then grow the KV cache (section 7.5).
6. Workstations: nothing to do if the name and port do not change, otherwise the new address (section 9).

## 4. Firewall

The server reaches vLLM (port 8000) and the Sparks' exporters (9835 GPU, 9100 machine) over the team network.
In duo mode, vLLM and the exporters are on the host network: ufw protects them, **nothing else must reach them**.

Spark 1:

```bash
sudo ufw allow from <SERVER_IP> to any port 8000,9835,9100 proto tcp
# The local Docker rule from SPARK-DUO.md (section 4) is no longer needed: LiteLLM and the MCP left the Spark
sudo ufw delete allow from 172.16.0.0/12 to any port 8000 proto tcp
sudo ufw status
```

Spark 2:

```bash
sudo ufw allow from <SERVER_IP> to any port 9835,9100 proto tcp
```

The cable rules (`allow in on enp1s0f0np0`…) do not change. Ray stays closed to the team network.

Single Spark (no duo): vLLM is not on the host network but published by Docker (`VLLM_ECOUTE=0.0.0.0`), and
**Docker bypasses ufw**: port 8000 is then reachable from the whole network, protected only by `VLLM_API_KEY`.

Server: only 443 or `HTTPS_PORT` (API, MCP) and 8443 (Open WebUI) are published on the network; LiteLLM (4000), Prometheus (9090) and
Open WebUI over HTTP (3000) listen on `127.0.0.1` only. With ufw on the server, allow SSH before enabling it
(Docker opens its published ports itself). On a server that also runs k3s, do not enable ufw without checking k3s's
firewall requirements first.

⚠ Between the server and Spark 1, traffic to vLLM is plain HTTP: prompts, answers and `VLLM_API_KEY` travel in
clear on the team network. ufw limits who can talk to vLLM, not who can listen on the network. Put the server on the
same switch as the Sparks, or add a tunnel (WireGuard) later if the network is not trusted.

## 5. SSH from Spark 1 to the server

At every model change, `modeles.py` (on Spark 1) copies the profile history and the Prometheus targets into the
server's `WS_DIR`, then launches the fixed evaluation there. It needs an SSH key **without a password**:

```bash
# Spark 1, account admin_spark4c7c
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_annexe -C "spark1 -> annex server"
ssh-copy-id -i ~/.ssh/id_annexe.pub admin@<SERVER_IP>
cat >> ~/.ssh/config <<'EOF'
Host <SERVER_IP>
  IdentityFile ~/.ssh/id_annexe
EOF
ssh -o BatchMode=yes admin@<SERVER_IP> true && echo SSH OK
```

The server account must belong to the `docker` group (the evaluation runs `docker compose exec` and a test container).

## 6. Prepare the server (without stopping the service)

```bash
# Server
sudo mkdir -p /home/admin/data/ws && sudo chown admin: /home/admin/data/ws
cd /home/admin/data/ws
git clone -b spark-duo https://github.com/Ameno1215/localIA.git ia-locale-annexe   # feat/annex-server until PR #27 is merged
cd ia-locale-annexe
```

Copy Spark 1's `.env` (same secrets: Open WebUI accounts, LiteLLM keys, MCP token and vLLM key stay valid):

```bash
# Spark 1
scp /home/admin_spark4c7c/data/ws/ia-locale-duo/.env admin@<SERVER_IP>:/home/admin/data/ws/ia-locale-annexe/.env
```

```bash
# Server
cd /home/admin/data/ws/ia-locale-annexe
chmod 600 .env
sed -i 's|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.yml:docker-compose.serveur.yml|; s|^WS_DIR=.*|WS_DIR=/home/admin/data/ws|' .env
cat >> .env <<'EOF'
VLLM_API_BASE=http://192.168.8.106:8000/v1
TEI_THREADS=4
HTTPS_PORT=9443     # only if 443 is already taken; check 9443 is free: sudo ss -ltnp | grep ':9443 '
EOF
grep -E "^(COMPOSE_FILE|WS_DIR|VLLM_API_BASE|VLLM_API_KEY|SPARK_HOSTNAME)=" .env    # VLLM_API_KEY not empty
mkdir -p ../{models,data,workspace,docs-internes,logs/rag,logs/caddy,prometheus/cibles,prometheus/data,evals}
```

The profile's `VLLM_*` lines and the `DUO_*` lines that came from Spark 1 have no effect here (the `vllm` service never starts there).

Embeddings and reranker for TEI on CPU (ONNX version of bge-m3, ~5 GB, internet required; otherwise copy them from
the test PC, which has the same ones):

```bash
./scripts/01-telecharger-modeles.sh --serveur
docker compose config --services     # postgres litellm tei-embed tei-rerank qdrant mcp-docs open-webui caddy node-exporter prometheus
docker compose pull && docker compose build mcp-docs
docker pull python:3.12-slim         # container for the fixed evaluation's code tests
```

The Spark's PyTorch weights of bge-m3 are not enough for TEI on CPU: do not copy them.

## 7. Cutover

### 7.1 Cut access, then back up the LiteLLM database (start of the downtime)

Postgres moves from ARM to x86: we carry a logical backup rather than the database files. First stop everything that
writes to it, otherwise requests arriving between the backup and the stop would be lost.

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
docker compose stop caddy open-webui litellm
docker compose exec -T postgres pg_dump -U litellm -Fc litellm > ~/litellm.dump
ls -lh ~/litellm.dump
```

### 7.2 Stop and copy

```bash
# Spark 1
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && docker compose down
cd /home/admin_spark4c7c/data/ws
sudo tar -czf ~/annexe-donnees.tgz --numeric-owner open-webui qdrant caddy prometheus logs evals data workspace docs-internes
scp ~/annexe-donnees.tgz ~/litellm.dump admin@<SERVER_IP>:
```

What goes and why: `open-webui` (accounts, conversations, feedback), `qdrant` (index of the standards and documents
uploaded to Open WebUI), `caddy` (**the same certificate authority**: workstations have nothing to reinstall),
`prometheus` (a year of metrics), `logs` (profile history, RAG and Caddy logs), `evals`, `data`, `workspace`,
`docs-internes`. Not `postgres` (backup above), nor `models` and `cache` (they stay for vLLM).

Spark 2 can stay up: its `ray-worker` waits for the head.

### 7.3 Start the server

```bash
# Server
cd /home/admin/data/ws
sudo tar -xzpf ~/annexe-donnees.tgz --numeric-owner -C /home/admin/data/ws
cd ia-locale-annexe
docker compose up -d postgres
until docker compose exec -T postgres pg_isready -U litellm; do sleep 2; done
docker compose exec -T postgres pg_restore -U litellm -d litellm --no-owner < ~/litellm.dump
docker compose up -d
docker compose ps
```

LiteLLM starts even if vLLM is not there yet; Open WebUI already answers on `https://<SPARK_HOSTNAME>:8443`.

Search in the standards: bge-m3 is still the same model, so the copied Qdrant index stays valid. If results seem
worse than before, reindex: `docker compose exec mcp-docs python ingest.py --reset` (with the model running, for
images).

### 7.4 Start the model alone on the Sparks

Spark 1, in `.env` (the "Annex server" block is at the bottom of `.env.spark.example`):

```bash
cd /home/admin_spark4c7c/data/ws/ia-locale-duo
nano .env
#   COMPOSE_FILE=docker-compose.yml:docker-compose.spark.yml:docker-compose.spark-duo.yml:docker-compose.spark-annexe.yml
#   ANNEXE_SSH=admin@<SERVER_IP>
#   ANNEXE_DOSSIER=/home/admin/data/ws/ia-locale-annexe
#   IP_SPARK1=192.168.8.106
#   IP_SPARK2=192.168.8.194
#   VLLM_GPU_UTIL_FIXE=0.68        # duo profile: the cache is raised in 7.5, not here
docker compose config --services     # vllm gpu-exporter node-exporter, nothing else
./scripts/modeles.py utiliser "$(sed -n 's/^VLLM_PROFIL=//p' .env)" --sans-redemarrer --sans-telecharger
grep -E "^VLLM_GPU_UTIL=" .env       # 0.68
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
```

Spark 2: restore its two lines (SPARK-DUO.md, section 5.5), then `docker compose up -d --force-recreate`.

Spark 1:

```bash
docker compose up -d
docker compose logs -f vllm          # "Available KV cache memory" must have grown, then "Application startup complete"
./scripts/modeles.py confirmer       # waits for vLLM, records the profile (stack: serveur-annexe), copies the history and targets
                                     # to the server, then launches the fixed evaluation there
```

### 7.5 Check, then raise the memory

On the server:

```bash
./scripts/02-verifier-spark.sh       # 5 [OK] lines: chat, tool, throughput, embeddings, reranker
curl -s http://127.0.0.1:9090/api/v1/targets | python3 -c "import json,sys; [print(t['labels']['job'], t['scrapeUrl'], t['health']) for t in json.load(sys.stdin)['data']['activeTargets']]"
                                     # vllm, gpu, machine, spark2, tei, qdrant, serveur: all "up"
```

Then one question in Open WebUI and a search in the standards from OpenCode.

Then give the freed memory to the KV cache. **For the duo profile `qwen3.8-flash-next-nvfp4-duo`, raising
`VLLM_GPU_UTIL_FIXE` does nothing**: the profile fixes the cache with `--kv-cache-memory 12884901888` (12 GiB per
Spark). Raise that value in `VLLM_EXTRA_ARGS` of `config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env`, in steps
(24 GiB = `25769803776`, then 32 GiB = `34359738368`), and at each step: `utiliser … --sans-redemarrer`,
copy the `.env` and `.env.vllm` to Spark 2, restart (7.4). Before each step, look at the free memory of both Sparks:
`free -g` (`available` column), and keep a margin of at least 3 to 4 GiB on the least free one.

For a profile **without** `--kv-cache-memory`, raise `VLLM_GPU_UTIL_FIXE` in steps instead (0.80, then 0.85). The
ceiling is **"free GiB ÷ 121.7" on the least free Spark** (model stopped), minus a margin of 3 to 4 GiB.
Disabling Ubuntu's graphical desktop on both Sparks gives back 1 to 3 GiB more:
`sudo systemctl set-default multi-user.target` then reboot.

## 8. RAG on CPU: what slows down and how to tune it

| Search step | Spark (before) | Server, CPU (after) |
|---|---|---|
| Embedding of the question (a few words) | GPU, a few ms | CPU, a few tens of ms |
| Qdrant | a few ms | same |
| **Reranker**: rereads `RAG_CANDIDATS` passages (20) of about 300 tokens | GPU, ~0.1 s | CPU, **in the order of 1 to a few seconds** depending on cores (estimate, to measure) |
| Document indexing | GPU | much slower, in the background |

Answer generation is not affected. Only questions that trigger a search in the standards wait for the reranker, once
per search.

**Measure.** The RAG log records each duration (`t_embed_ms`, `t_rerank_ms`, `t_total_ms`): compare before and after
the cutover.

```bash
# Server: p50 and p95 of the reranker over the latest searches
cat ../logs/rag/rag-*.jsonl | python3 -c "
import json,sys,statistics as s
t=sorted(e['t_rerank_ms'] for e in map(json.loads,sys.stdin) if e.get('t_rerank_ms') is not None)[-200:]
print(len(t),'searches  p50',t[len(t)//2],'ms  p95',t[int(len(t)*.95)],'ms')"
```

**Tune**, from simplest to most effective:

1. `TEI_THREADS`: more cores for the reranker (up to the number of physical cores minus 2).
2. `RAG_CANDIDATS=10`: half as many passages to reread, so about twice as fast; check it on the `normes`
   evaluation (`./scripts/evaluer.py --seulement normes`), because a good passage may no longer be reread.
3. A GPU for the RAG, on the server or another machine on the network (even a small card: bge-m3 and the reranker fit
   in 3 GB). Run the GPU version of TEI there, then in the server's `.env` `EMBED_URL=http://<machine>:<port>` and
   `RERANK_URL=…` (`RAG_BACKEND=vllm` if it is vLLM in pooling mode); also change `api_base` of `bge-m3` in
   `config/litellm.yaml` for Open WebUI.

After a change: `docker compose up -d mcp-docs tei-embed tei-rerank`.

## 9. Workstations

- **The port changes** (`HTTPS_PORT=9443`): every OpenCode workstation must rerun
  `installer-opencode.sh --serveur https://<server>:9443 … --mcp https://<server>:9443/mcp` (GUIDE, section 8), even
  if the name stays the same. Open WebUI's address (8443) does not change.
- **The name does not change** and the port stays 443: if `SPARK_HOSTNAME` is a DNS name (`spark1.lan`), point it at the
  server's IP. Caddy presents a certificate signed by the same authority (the `caddy` folder was copied): nothing to
  do on the workstations.
- **The name changes** (or it was Spark 1's IP): put the new name in the server's `SPARK_HOSTNAME`,
  `docker compose up -d caddy mcp-docs`, then on each workstation rerun
  `installer-opencode.sh --serveur https://<server> … --mcp https://<server>/mcp` (GUIDE, section 8) and give the
  new Open WebUI address. The certificate authority stays the same.

## 10. Logs, metrics, evaluations

Everything used to compare models is now **on the server**, in its `WS_DIR`:

| Data | Written by | Where |
|---|---|---|
| Profile history (`profils.jsonl`, `pile` field) | `modeles.py` on Spark 1, copied over SSH | `logs/profils.jsonl` (both machines) |
| Prometheus targets (`vllm.json`, `spark1.json`, `spark2.json`) | `modeles.py` on Spark 1, copied over SSH | `prometheus/cibles/` |
| vLLM, GPU and machine metrics of both Sparks, TEI, Qdrant, server | the server's Prometheus | `prometheus/data` (the Spark's history was copied) |
| LiteLLM requests, Open WebUI feedback, RAG log, Caddy access | server services | as before |
| Fixed evaluations | `evaluer.py`, run on the server | `evals/` |

- **Per-profile report**: on the server, `./scripts/rapport-modeles.py --depuis 2026-11-01`.
- **Evaluation**: launched on the server by `modeles.py confirmer` (over SSH). By hand, on the server:
  `./scripts/evaluer.py` (the profile is read from the history, never from the `VLLM_PROFIL` copied from Spark 1).
- **Prometheus**: `http://127.0.0.1:9090` on the server (tunnel: `ssh -L 9090:127.0.0.1:9090 admin@<SERVER_IP>`).
  The vLLM targets now carry `pile="serveur-annexe"`: compare before and after the cutover, for example
  `histogram_quantile(0.95, sum by (le, pile) (rate(vllm:time_to_first_token_seconds_bucket[1h])))`.
- **Prometheus history**: the Sparks' series keep their job names (`vllm`, `gpu`, `machine`, `spark2`);
  only the `instance` label changes (IP instead of container name). Embeddings move from job `vllm-pooling` to job `tei`.
- If the SSH copy failed (⚠ message from `modeles.py`), the server's Prometheus does not know the new profile:
  fix SSH, then `./scripts/modeles.py confirmer --sans-eval` on Spark 1.

## 11. Rolling back

Spark 1's data was not erased: you can return to the full stack on Spark 1 at any time.
What was written on the server since the cutover (conversations, new keys, metrics) stays there; copy it back the
other way if needed (same method, section 7).

```bash
# Server
cd /home/admin/data/ws/ia-locale-annexe && docker compose down
# Spark 1: remove ":docker-compose.spark-annexe.yml" from COMPOSE_FILE, comment out ANNEXE_SSH and VLLM_GPU_UTIL_FIXE
cd /home/admin_spark4c7c/data/ws/ia-locale-duo && nano .env
./scripts/modeles.py utiliser "$(sed -n 's/^VLLM_PROFIL=//p' .env)" --sans-redemarrer --sans-telecharger   # puts 0.68 back
scp .env .env.vllm admin_spark19e5@192.168.100.11:/home/admin_spark19e5/data/ws/ia-locale-duo/
# Spark 2: restore its two lines (SPARK-DUO.md 5.5), docker compose up -d --force-recreate
# Spark 1
docker compose up -d && ./scripts/modeles.py confirmer --sans-eval
sudo ufw allow from 172.16.0.0/12 to any port 8000 proto tcp
```

## 12. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `required variable VLLM_API_BASE is missing` on any `docker compose` command on the server | `VLLM_API_BASE` missing from the server's `.env` (section 6) |
| Open WebUI or OpenCode: error 500 / `Connection refused` to the model | From the server: `curl -s -H "Authorization: Bearer <VLLM_API_KEY>" http://192.168.8.106:8000/v1/models`. Fails: Spark 1's ufw (section 4) or vLLM stopped. `401`: `VLLM_API_KEY` differs between server and Spark |
| Prometheus: `vllm`, `gpu` or `machine` target "down" | ufw (section 4); empty `spark1.json`: rerun `modeles.py confirmer --sans-eval` on Spark 1 with `ANNEXE_SSH` and `IP_SPARK1` filled in |
| `spark2` target "down" | Spark 2's ufw (section 4), or `IP_SPARK2` = cable IP instead of the team network |
| `⚠ Copie vers le serveur annexe impossible` | `ssh -o BatchMode=yes admin@<SERVER_IP> true` from Spark 1 (section 5); `ANNEXE_DOSSIER` must contain the server's `.env` |
| `tei-embed` restarts in a loop | bge-m3 without ONNX version: `./scripts/01-telecharger-modeles.sh --serveur` |
| Slow searches in the standards | Section 8 |
| `Free memory on device … less than desired GPU memory utilization` | `VLLM_GPU_UTIL_FIXE` too high for one of the Sparks: go down one step (section 7.5), drop the disk cache (SPARK-DUO.md, section 9) |
| Qdrant does not start, or collections empty after the copy | The storage format is not guaranteed between ARM and x86. Standards: `docker compose exec mcp-docs python ingest.py --reset`. Documents uploaded to Open WebUI: admin settings → Documents → "Reindex Knowledge Base Vectors" |
| Web panel (port 7000) empty on Spark 1 | Normal: it now only sees vLLM and the exporters. Run it on the server (`./scripts/panneau.sh`, SSH tunnel to its port 7000) |
| `pg_restore`: "already exists" errors | LiteLLM started before the restore and created its tables: `docker compose down`, empty the server's `WS_DIR/postgres`, redo 7.3 |

## 13. Test the architecture and compare it to the 10/12 reference

The reference is the duo campaign of 10/12/2026 (whole stack on Spark 1): settings in
`config/references/duo-20261210.env`, results archived on Spark 1 in `/data/ws/reference-duo-20261210/`.
We replay **the same campaign** (`--protocole reference`, phases 1 to 3 and 6) from the server, with the `serveur`
bench profile of `bench/config.toml`: same steps and thresholds as the `spark` profile, vLLM reached over the team
network, TEI on CPU, Spark logs collected over ssh. Three runs, one change at a time:

| Run | Stack | vLLM settings | What it measures |
|---|---|---|---|
| A | everything on Spark 1 | 10/12 reference | already done |
| B | annex server | **identical to A** (`VLLM_GPU_UTIL_FIXE=0.68`, `--kv-cache-memory` 12 GiB) | the cost of the network and of the CPU RAG |
| C | annex server | bigger KV cache (13.3) | the gain from the freed memory |

### 13.1 The server alone (nothing changes on the Sparks)

Do this while the Sparks are serving or being tuned.

1. Sections 1, 2 and 6. For a dry run, a fresh `.env` is enough (generated secrets); Spark 1's is only for the cutover.
2. `docker compose up -d`, then `docker compose ps`: everything is `healthy`. Open WebUI answers on `https://<server>:8443`;
   questions to the model fail (the server does not reach vLLM yet), which is normal.
3. Put the same documents in `WS_DIR/docs-internes` as on Spark 1 (including the GlobalPlatform specification:
   the recall@5 questions are about it), then index: `docker compose exec mcp-docs python ingest.py --reset`.
   Note the duration: on CPU it is much longer than on the Spark.
4. **Phase 3 (RAG) on the server**, without vLLM:
   ```bash
   docker compose run --rm --no-deps -v ./bench:/b/bench -w /b mcp-docs python -m bench rag --profil serveur
   ```
   Compare with the reference's phase 3 JSON: embedding, rerank (target p95 < 500 ms at 50 candidates) and Qdrant
   latencies, recall@5. This is the only item that should get worse. If it is far from the target:
   section 8 (`TEI_THREADS`, `RAG_CANDIDATS`, small GPU), and find out **before** the cutover.

### 13.2 Run B: same vLLM, stack on the server

After tuning on the Sparks is finished, in a slot when nobody uses them.

1. Sections 4, 5 and 7.1 to 7.4, keeping `VLLM_GPU_UTIL_FIXE=0.68` and the profile `qwen3.8-flash-next-nvfp4-duo`
   (the same as in A).
2. Authorize the **server's** ssh key on both Spark accounts (the bench restarts vLLM and collects logs over ssh,
   on the team network):
   ```bash
   # Server
   ssh-copy-id admin_spark4c7c@192.168.8.106 && ssh-copy-id admin_spark19e5@192.168.8.194
   ```
3. Checks from section 7.5, then the same commit on both sides: `git log --oneline -1` on the server and on
   Spark 1 (the campaign also notes it, `version` and `spark1-version` logs).
4. As for A: restart both Sparks, relaunch the duo, then on the server, in `tmux`:
   ```bash
   python3 -m bench campagne --profil serveur --protocole reference --phases 1-3,6
   ```
   Phase 0 (cable) does not depend on the server: no need to replay it. If the startup probe stays slow after the
   restarts (⚠ in the summary), the run is not comparable: redo it.

Expected: phase 1 and phase 2 at A's level (the network adds less than a millisecond per request), phase 3 slower.

### 13.3 Run C: more KV cache

The reference profile fixes the KV cache at 12 GiB with `--kv-cache-memory 12884901888`: as long as that option is
there, raising `VLLM_GPU_UTIL_FIXE` does not grow the cache. To use the freed memory, increase `--kv-cache-memory`
in the profile (in steps, for example 24 then 32 GiB), checking before each step the free memory of both Sparks
(section 7.5) and, at startup, vLLM's `KV cache` line. Then replay the campaign as in 13.2.

Expected: fewer preemptions and a better knee at 16 clients in 64K (phase 1) and at 30–45 developers (phase 2).

### 13.4 Compare

- `python3 -m bench rapport --profil serveur` gives the go / no-go of B (then C), to put next to A's
  (archived on Spark 1).
- Figures to take from A: at 32K in cache mode, 1 client 32.4 tok/s and TTFT p95 0.8 s; 8 clients 113 tok/s
  combined and TTFT p95 2.5 s.
- Measurement spread: the same config replayed varies by several percent (bench/README.md, reference protocol).
  A B − A gap of that size is not an effect of the server; play B twice if the difference matters.
- Keep each run's config as for A: copy of the server's and Spark 1's `.env` without the secrets in
  `config/references/` (for example `annexe-<date>.env`). Results stay out of the repo (it is public).
