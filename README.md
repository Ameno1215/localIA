# IA locale

An AI platform that runs entirely on our own machines:
- **a coding agent** in the style of Claude Code (OpenCode);
- **search in the internal standards** (RAG);
- **a web chat** with user accounts.

It currently runs on a test PC (8 GB RTX) and is ready to move to the DGX Spark.

📖 **All the documentation is in [GUIDE.md](GUIDE.md)**: how it works, how to use it, moving to the Spark, troubleshooting.

| File | What it is for |
|---|---|
| [GUIDE.md](GUIDE.md) | Understand and use the platform |
| [SPARK-PREMIER-DEMARRAGE.md](SPARK-PREMIER-DEMARRAGE.md) | **Test on the DGX Spark**, step by step (`spark` branch) |
| [SPARK-DUO.md](SPARK-DUO.md) | Link two Sparks for a larger model (validated on 09/11/2026). See also the section below |
| [docs/](docs/) | Notes, reflections, decisions and architecture diagrams (Markdown + Mermaid) |
| [AUDIT-NVIDIA.md](AUDIT-NVIDIA.md) | Gaps with the official NVIDIA tutorials and recipes, and the fixes made |
| [PLAN-EVALUATION.md](PLAN-EVALUATION.md) | Compare models: public benchmarks ready to run (`scripts/bench-public.py`) and a per-use-case plan (C code, bugs, docs, requirements, RAG, load) |
| [bench/README.md](bench/README.md) | Load and limit tests for the Spark cluster (phases 0 to 7 of the test plan, up to the go / no-go table) |

> Note: the documentation is in English. File names, script names, folder names (`docs-internes/`, `scripts/…`) and some messages printed by the scripts remain in French.

## Quick start

```bash
./scripts/panneau.sh
```

1. **Open the panel** at http://localhost:7000, then click "Mode agent de code" (coding agent mode). Wait about 2 minutes until `vllm` shows as "En marche" (running).
2. **Code with the agent**, in your project:
   ```bash
   cd my-project
   opencode
   ```
3. **Chat in the browser** at http://localhost:3000.

## First-time workstation setup

```bash
./scripts/creer-cle-utilisateur.sh first.last
```

Creates the personal key, on the server side. It is shown only once: keep it.

```bash
./scripts/installer-opencode.sh
```

Installs OpenCode and configures it. The script asks for the key. Details are in section 4 of the guide.

## Server installation (once)

```bash
./scripts/00-prerequis.sh
```

On the test PC: installs the NVIDIA driver, Docker compose, the NVIDIA Container Toolkit and Python (sudo, reboot afterwards). On the DGX Spark: installs nothing (driver and Docker are already in place), it only checks and prepares the download tool.

```bash
./scripts/01-telecharger-modeles.sh
```

Downloads the models (add `--spark` on the DGX Spark).

```bash
cp .env.example .env
docker compose up -d
```

Creates the configuration from the template (remember to change the secrets), then starts the stack.

## Status (test PC as of 12/10/2026; Spark configuration as of 22/10/2026)

| Component | Status |
|---|---|
| Local model `qwen-local` (Qwen3.5-4B AWQ, 64K context) | ✅ tested |
| OpenCode coding agent (local files, diffs, commands, ongoing conversation) | ✅ tested |
| Search in the standards (RAG + MCP) | ✅ tested, with the sample standard only |
| Per-person keys and quotas (LiteLLM) | ✅ tested |
| Web control panel | ✅ tested |
| Open WebUI | ⚠️ ready, admin account to create |
| `normes` LoRA fine-tuning | ⏳ scripts ready, not yet run |
| DGX Spark configuration (`spark` branch, Nemotron 3.5 Super VL 120B model) | ⏳ ready and verified on the PC (Docker rendering, scripts), **never run on a Spark**: see [SPARK-PREMIER-DEMARRAGE.md](SPARK-PREMIER-DEMARRAGE.md) |

## Trying the duo (2 Sparks) next to the 1-Spark installation

Keep the current folder (`spark` branch) untouched, and clone the repository a second time on the `spark-duo` branch. The full step-by-step (cable, firewall, copies, startup, troubleshooting) is in [SPARK-DUO.md](SPARK-DUO.md), validated on both Sparks on 09/11/2026. In short, in the duo folder only `.env` and `.env.vllm` differ:

| Setting | 1-Spark folder | Duo folder, Spark 1 | Duo folder, Spark 2 |
|---|---|---|---|
| Branch | `spark` | `spark-duo` | `spark-duo` |
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.spark.yml` | `…:docker-compose.spark-duo.yml` added | `docker-compose.spark-worker.yml` |
| `WS_DIR` | absolute path of the data | **the same absolute path** | Spark 2's own (its service account, its path) |
| `VLLM_IMAGE` | the profile's | an image **with Ray** (`eugr/spark-vllm`) | the same |
| `VLLM_GPU_UTIL` | the profile's (0.74) | **0.68** | the same |
| `VLLM_API_KEY` | empty | a key | the same key |
| `DUO_*` (interface, card, **cable** IP) | absent | filled in | identical to Spark 1 |
| Secrets, `.env.vllm` | yours | copied as is | copied as is |

Only one of the two folders runs at a time: `docker compose down` in one before `docker compose up -d` in the other (same ports, same databases).
