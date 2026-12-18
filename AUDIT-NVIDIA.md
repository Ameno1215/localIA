# Audit: my stack against the NVIDIA tutorials for the DGX Spark

Date: 21/10/2026. `spark` branch. No test was done on a real Spark: this audit compares files, not measurements on your machine.

## Status: fixes applied on 21/10/2026

Sections 3 to 5 below describe the state **before** the fixes. The plan in section 7 has been applied:

| # | Fix | Done |
|---|---|---|
| 1 | Panel: GPU `N/A` accepted, unified memory shown through the RAM gauge | yes, tested with both output formats |
| 2 | `shm_size`, `ulimits` and compilation caches in the Spark base | yes, Compose rendering verified |
| 3 | Default model aligned with the NVIDIA recipe (NGC image, `qwen3_xml`, 0.8, MTP 4, `safetensors`) | yes |
| 4 | Bolt replaced by the NVIDIA recipe; `services/vllm-bolt/` and the build code removed | yes |
| 5 | Images pinned and profiles aligned: Flash Next, Super VL, Qwen3.8 27B, Lightning (drafts downloaded with the model) | yes, all 8 profiles render without error |
| 6 | OpenCode: output limit 4096 → 32768 | yes in `clients/opencode.json` |
| 7 | Check at first startup on the Spark | **still to do on the machine** |

What could NOT be verified here: the actual launch of the containers (no Spark GPU), and `vllm` working inside the NGC image (only its availability on ARM64 is confirmed). A workstation that is already installed keeps its old `~/.config/opencode/opencode.json` (limit 4096) until `installer-opencode.sh` is run again.

## 1. What NVIDIA provides, and its limits

| Source | Content | Remark |
|---|---|---|
| [Playbook "vLLM on One Device"](https://github.com/NVIDIA/dgx-spark-playbooks/tree/main/nvidia/playbook-vllm) | Run vLLM on a Spark, test the API and tool calls | Single user, access through an SSH tunnel or NVIDIA Sync |
| [Playbook "Open WebUI"](https://github.com/NVIDIA/dgx-spark-playbooks/tree/main/nvidia/playbook-open-webui) | The web chat | Relies on **Ollama**, not on vLLM |
| [Playbook "CLI Coding Agent"](https://github.com/NVIDIA/dgx-spark-playbooks/tree/main/nvidia/playbook-cli-coding-agent) | OpenCode, Claude Code, Codex | Also relies on **Ollama** (`ollama launch opencode`) |
| [Recipes "Local AI Inference"](https://github.com/NVIDIA/local-ai-inference-recipes) | One recipe per model and per machine, **validated and measured** (throughput included) | The most precise reference for the settings |

No NVIDIA tutorial describes an installation **for a team** (per-person keys, HTTPS, vLLM behind LiteLLM). The architecture gaps below are therefore intentional. The **vLLM settings** gaps, however, are to be fixed.

NVIDIA states that its recipes were "created with the help of an AI" and must be validated before use. They remain the best base available.

## 2. Summary

| Area | Verdict |
|---|---|
| vLLM settings of the default model | 5 gaps with the recipe validated by NVIDIA |
| Docker image | Gap: NVIDIA validates its NGC container, not the `vllm/vllm-openai` image |
| Isolation, shared memory, caches | 3 settings are missing that NVIDIA puts in all its recipes |
| Profiles of the other models | The 5 profiles that have an NVIDIA recipe differ from it (1 of them only by an image tag) |
| Web panel | **Probable bug on the Spark** |
| OpenCode | Output limit too low |
| Security, multi-user, offline | Ahead of the NVIDIA tutorials |

## 3. Gaps to fix

### 3.1 Probable panel bug on the Spark
NVIDIA states that on the Spark `nvidia-smi --query-gpu` returns `N/A` for the memory fields (unified memory). `panneau/server.py` converts these fields with `int(...)`: from reading the code, this raises an error and the panel's status page no longer displays (not verified on a Spark).
**Fix:** accept `N/A` and show the unified memory from `/proc/meminfo`.

### 3.2 Settings missing from the Spark base
| Setting | NVIDIA (all recipes) | My stack |
|---|---|---|
| `--shm-size=16g` | yes | no |
| `--ulimit memlock=-1` and `stack=67108864` | yes | no |
| Persistent caches `~/.cache/vllm`, `flashinfer`, `~/.triton` | yes | only in the Flash Next profile |

Without the caches, every container recreation recompiles the kernels, which lengthens startup. NVIDIA notes that the first startup can include downloads, compilation and kernel tuning.
**Fix:** add them to `docker-compose.spark.yml` for all models.

### 3.3 Default model: Qwen3.6-35B-A3B NVFP4

> **Update of 22/10/2026:** the Spark's default model is now Nemotron 3.5 Super VL 120B-A12B NVFP4 (NVIDIA recipe validated on 15/10/2026, driver 580.159). Qwen3.6-35B remains available as a fallback profile.
NVIDIA recipe validated on 19/10/2026 (measured at **124 tok/s** for code generation).

| Parameter | NVIDIA | My stack |
|---|---|---|
| Image | `nvcr.io/nvidia/vllm:26.10.pre1-py3` (vLLM 0.31, NVIDIA build) | `vllm/vllm-openai:v0.30.0` |
| `--tool-call-parser` | `qwen3_xml` | `qwen3_coder` |
| `--gpu-memory-utilization` | 0.8 | 0.5 |
| MTP speculative tokens | 4 | 3 |
| `--load-format` | `safetensors` | `fastsafetensors` |
| Identical | `--kv-cache-dtype fp8`, FlashInfer, Marlin, 262144, 8 sequences, 8192 tokens per batch, chunked prefill, prefix caching, `qwen3` reasoning parser | same |

The NGC container is public and exists on ARM64 (verified). The tool parser matters: a format error can break OpenCode's tool calls.
About the 0.8: with the embeddings (0.08), the total is 0.88, which matches your target of ~90%.

### 3.4 Other profiles
| Profile | Gap with the NVIDIA recipe |
|---|---|
| `bolt-74b-a9b-24gb` | **Too complicated.** NVIDIA uses `eugr/spark-vllm:nightly-20261015`, without `b12x` or a plugin, with `--load-format instanttensor`, `nemotron_v3` parser and `LiLiCorr` draft (DFlash, 7 tokens). My Dockerfile and my pinned image are useless. NVIDIA measures **89 tok/s** |
| `qwen3.8-flash-next-fp4-local` | NVIDIA pins the image to `nightly-20261015`; I used `latest`. The rest is identical |
| `nemotron-3.5-super-vl-120b-a12b-nvfp4` | NVIDIA: image `eugr/spark-vllm:latest`, `LiLiCorr` draft (DFlash), Mamba options, `instanttensor`. My profile: official vLLM, no draft |
| `qwen3.8-27b-nvfp4` | NVIDIA: DFlash draft `z-lab/Qwen3.8-27B-DFlash2`, `--gpu-memory-utilization 0.60`, kernel settings. My profile: MTP with 5 tokens, 0.7, `qwen38` image |
| `nemotron-3.5-lightning-30b-a3b-nvfp4` | NVIDIA: pinned `eugr` image, DSpark draft (7 tokens), `qwen3_xml` parser. **144 tok/s** measured. My profile: MTP, `qwen3_coder` parser |

### 3.5 OpenCode: output limit of 4096
`clients/opencode.json` limits the output to 4096 tokens. Reasoning models spend their budget thinking: NVIDIA reports empty answers (`content: null` with `finish_reason: length`) when `max_tokens` runs out. Its throughput tests generate 8192 tokens.
**Fix:** raise the limit to 16384 or 32768.

## 4. Speed measured by NVIDIA (code generation, 1 request)

| Model | Throughput | Memory used |
|---|---|---|
| Nemotron 3.5 Lightning 30B-A3B | 144 tok/s | 18 GB |
| Qwen3.6-35B-A3B | 124 tok/s | 21 GB |
| Bolt 74B-A9B | 89 tok/s | 24 GB |
| Nemotron 3.5 Super VL 120B-A12B | 51 tok/s | 91 GB |
| Qwen3.8 Flash Next | 38 tok/s | ~100 GB |
| Qwen3.8 27B (dense) | 37 tok/s | 32 GB |

**Consequence:** using 90% of the memory is not a speed gain. Models of 90 to 100 GB are three times slower than the default model. Bolt is the best announced compromise: a large model (74 B) for 24 GB, at 89 tok/s. These figures measure a single request; at 8 users, throughput per person drops.

## 5. Where the stack goes further than the tutorials

| Topic | NVIDIA tutorials | My stack |
|---|---|---|
| Access | `--network host`, unauthenticated API, SSH tunnel | Isolated network, HTTPS (Caddy), per-person key (LiteLLM) |
| Users | A single one | Several, with quotas and tracking |
| Offline | Download from Hugging Face | Local models, `HF_HUB_OFFLINE=1` |
| Versions | Frequent `latest` tags | Pinned images (except Flash Next) |
| Search in the standards | Absent | Qdrant, reranker, MCP |
| Verification | Manual `curl` commands | `02-verifier-spark.sh` |

NVIDIA says it itself: an API exposed on `0.0.0.0` without control is an evaluation configuration.

## 6. Intentional gaps, to keep
- **vLLM instead of Ollama**: the Open WebUI and OpenCode playbooks use Ollama. vLLM handles several parallel users better.
- **Open WebUI without built-in Ollama**: NVIDIA uses the `open-webui:ollama` image. Mine is the standard image, connected to LiteLLM.
- **No NVIDIA Sync**: access goes through Caddy for the whole team.
- **Context**: NVIDIA recommends at least 32K, ideally 64K or more, for agents. My profiles are at 131K or 262K.

## 7. Action plan by priority
1. Fix the panel (3.1).
2. Add `shm_size`, `ulimits` and the caches to the Spark base (3.2).
3. Align the default model with the NVIDIA recipe: NGC image, `qwen3_xml`, 0.8, MTP 4 (3.3).
4. Replace the Bolt profile with the NVIDIA recipe and delete `services/vllm-bolt/` (3.4).
5. Pin the images of Flash Next, Super VL, Qwen3.8 27B and Lightning (3.4).
6. Raise OpenCode's output limit (3.5).
7. At first startup on the Spark: `./scripts/02-verifier-spark.sh`, then compare throughput with the "Throughput" column of table 4.

## 8. What this audit does not cover
- No measurement on a real Spark.
- The NGC container was not launched: only its availability on ARM64 is verified.
- The NVIDIA recipes were not read line by line for options not listed here.
- Drivers: the recipes were validated with driver 580.x and CUDA 13.x on Ubuntu 24.04 (DGX OS). To compare with `nvidia-smi` on the Spark.
