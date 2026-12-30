# Candidates: models and configurations (stage 1)

> **Date**: 2026-11-17 · **Author**: Antonin · **Status**: draft, to be completed

Working table for stage 1 of the [benchmark process](benchmark-modeles.md). It is prefilled with the profiles already in `config/modeles-spark/` (figures taken from their comments); the published-benchmark columns remain to be filled in, with the source and conditions of each figure.

Legend for the number of Sparks: the minimum for the model to fit with room left for the KV cache.

## "Large" role: only with 4 Sparks (family A)

| Model | Total / active | Quant. | Weights | Min. Sparks | Spark recipe | License | Published throughput | Published benchmarks (source, conditions) | Status |
|---|---|---|---|---|---|---|---|---|---|
| Nemotron 3 Ultra | 550 B / ? | ? | ? | 4 ? | ? | ? | ? | | to check: quantized size, multi-Spark recipe |
| GLM-5.3-Flash | ? | NVFP4 | ? | 4 (TP=4) | Community 4-Spark (Hugging Face discussion LibertAIDAI) | ? | ? | | Published KV reserve ~6.3 M tokens at TP=4 (~95 sessions at 64k), see [load test plan](plan-tests-charge.md#the-kv-cache-the-first-wall) |
| _to complete_ | | | | | | | | | |

## "Medium" role: 1 to 3 Sparks (families B, C, D)

| Model | Total / active | Quant. | Weights | Min. Sparks | Spark recipe | License | Published throughput | Published benchmarks (source, conditions) | Status |
|---|---|---|---|---|---|---|---|---|---|
| Qwen3.8 Flash Next | 125 B / 6 B | NVFP4 | ~133 GB | 2 | Community 2-Spark (MiaAI-Lab) | ? | 45.7 tok/s (1 req.), 174 tok/s at 8 req. (recipe author) | Aider polyglot 74.2% (recipe author) | Profile `qwen3.8-flash-next-nvfp4-duo`, being tried in duo |
| Qwen3.8 Flash Next FP4-Local | 125 B / 6 B | local FP4 | ~103 GB | 1 (barely) | NVIDIA, 15/10/2026 | ? | 37.8 tok/s | GPQA Diamond 91.5% (BF16: 92.2%), ToolEvalBench 88.7% (NVIDIA) | Profile `qwen3.8-flash-next-fp4-local`, untested |
| Nemotron 3.5 Super VL | 120 B / 12 B | NVFP4 | 75 GB | 1, better at 2 | NVIDIA, 15/10/2026 | ? | 51 tok/s (1 Spark, NVIDIA); ~28 tok/s measured in duo without speculative decoding | | Current default profile, validated in duo on 2026-11-09 |
| Ornith 1.5 122B | 122 B / ? | NVFP4 | ~70 GB | 1 | None | MIT | ? | SWE-bench Verified 84.5, TerminalBench 2.1 81.2 (publisher, **unverified**) | Experimental |
| DeepSeek V4-Flash | ? | ? | ? | 2 (TP=2) | Community 2-Spark (elsung) | ? | ? | | Challenger; published KV reserve ~1.1 M tokens in FP8 KV (~17 sessions at 64k), `code-agent` model in the examples of the [load test plan](plan-tests-charge.md) |
| _to complete_ | | | | | | | | | |

## "Small and fast" role: 1 Spark, or next to another model

| Model | Total / active | Quant. | Weights | Min. Sparks | Spark recipe | License | Published throughput | Published benchmarks (source, conditions) | Status |
|---|---|---|---|---|---|---|---|---|---|
| Nemotron 3.5 Lightning | 30 B / 3 B | NVFP4 | ~18 GB | 1 (shareable) | NVIDIA, 20/10/2026 | ? | 144 tok/s (NVIDIA) | | Profile `nemotron-3.5-lightning-30b-a3b-nvfp4` |
| Qwen3.6-35B-A3B | 35 B / 3 B | NVFP4 | ? | 1 (shareable) | NVIDIA, 19/10/2026 | ? | 124 tok/s (NVIDIA) | | Former default model |
| Qwen3.6-35B-A3B | 35 B / 3 B | FP8 | ? | 1 | recipes.vllm.ai (GB10 verified) | ? | ? | | Profile `qwen3.6-35b-a3b-fp8` |
| Nemotron 3.5 Bolt | 74 B / 9 B | ~2 bits (experts) | 24 GB | 1 (shareable) | NVIDIA, 15/10/2026 | ? | 89 tok/s (NVIDIA) | | Designed for local agents |
| Qwen3.8-27B | 27 B (dense) | NVFP4 | ? | 1 | NVIDIA, 19/10/2026 | ? | 37 tok/s (NVIDIA) | | Dense: slower than the MoEs; closer to "medium" in quality |
| _to complete_ | | | | | | | | | |

## Configurations to evaluate

One row per combination that makes sense on 4 Sparks. To fill in once the shortlist of models is known.

| Config. | Family | Spark 1 | Spark 2 | Spark 3 | Spark 4 | Notes |
|---|---|---|---|---|---|---|
| A1 | A | L (TP4) | L | L | L | |
| B1 | B | M (TP2) | M | S1 | S2 | |
| B2 | B | M (TP2) | M | S1 | S1 (replica) | |
| C1 | C | M+ (PP3) | M+ | M+ | S | Check that vLLM accepts splitting across 3 |
| D1 | D | M1 (TP2) | M1 | M2 (TP2) | M2 | |

## Sources to consult

- Model cards on Hugging Face (publisher benchmarks, conditions often at the bottom of the page).
- NVIDIA recipes for the DGX Spark (github.com/NVIDIA/local-ai-inference-recipes): measured throughput and sometimes quantized accuracy vs BF16.
- recipes.vllm.ai: GB10 compatibility status.
- Independent public leaderboards (benchmark aggregators, LMArena): useful to cross-check publisher figures.
- `./scripts/modeles.py nouveautes` and `chercher`: recent models published by NVIDIA and other publishers.
