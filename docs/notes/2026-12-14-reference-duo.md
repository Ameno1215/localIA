# Spark duo reference (10 to 14/12/2026)

> **Date**: 2026-12-14 · **Author**: Antonin · **Status**: up to date

## Context

First complete reference of the duo (2 Sparks, vLLM TP2 on Ray) after the network diagnosis of 9/12 and the vLLM tuning of 10/12. It serves as a comparison point for the next models and for the architecture with an annex server.

- Model: Qwen3.8-Flash-Next-NVFP4, image `eugr/spark-vllm:nightly-20261015`, expert parallel, prefix cache.
- Settings: `VLLM_MAX_SEQS=16`, `--kv-cache-memory 12884901888` (12 GiB, 959,120 tokens), `--max-num-batched-tokens 8192`, `VLLM_GPU_UTIL=0.68`, MTU 9000, `NCCL_IGNORE_CPU_AFFINITY=1`, two HCAs.
- Full configuration (no secrets): [config/references/duo-20261210.env](../../config/references/duo-20261210.env); profile: [config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env](../../config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env).
- Raw results in [2026-12-14-reference-duo/](2026-12-14-reference-duo/) (copies of `bench/resultats/` and of the public benchmark summaries; the lists of documents retrieved by the RAG are removed). The three reports there are archived copies and have been translated; the bench script still generates them in French.

## Content

### Network (phase 0, two runs)

| | 10/12 | 11/12 | Threshold |
|---|---|---|---|
| NCCL all-reduce, large messages (3 trials) | 22.9 / 23.0 / 22.9 GB/s | 22.7 / 22.8 / 22.6 GB/s | ≥ 10 |
| Spread between trials | 0.6% | 0.8% | < 5% |
| `ib_write_bw` Spark 1 → 2 | 109 Gb/s | 109 Gb/s | ≥ 80 |
| NCCL 8-byte latency | 23–32 µs | 24–36 µs | — |
| Transport / RoCE losses | NET/IB, 0 | NET/IB, 0 | 0 |

The network is no longer the limiting factor (issue #32, closed on 14/12).

### Reference campaigns (`--protocole reference`, phases 0-3 and 6)

Phase 1, prefix-cache mode at 32K: TTFT p95 / per-client speed p95 / total throughput.

| Clients | 1st run (10/12) | 2nd run (11/12) |
|---|---|---|
| 1 | 0.8 s / 32.4 / 30 tok/s | 1.2 s / 27.4 / 27 tok/s |
| 4 | 1.4 s / 22.8 / 79 tok/s | 2.0 s / 20.4 / 73 tok/s |
| 8 | 2.5 s / 16.3 / 113 tok/s | 4.2 s / 14.4 / 104 tok/s |
| 16 | 7.1 s / 5.8 / 136 tok/s | 12.3 s / 5.6 / 124 tok/s |
| 64K, 4 clients | 1.4 s | 38 s |

Phase 2, TTFT p95: 19.6 s at 10 devs and 182 s at 30 devs on 10/12, versus 29.5 s and 291 s on 11/12; 0 errors, 0 preemptions.
Phase 3: recall@5 93% with reranker, 82% without (28 questions). Rerank p95 114 ms at 1 request and 586 ms at 8 alone; 381 ms and 2.6 s during the campaign.

The 2nd run was half slow: the probe barely classed it as fast (28.1 tok/s at p95, threshold 28). It therefore does not measure the normal gap between two runs. The slow mode can also appear during service: probe at 24.9 tok/s on 11/12 at 15:54, with no restart since the day before. The 13/12 probe was run at the 30 tok/s threshold (30.5, fast on the first try).

### 8 h endurance (13 to 14/12, 21 devs, average context about 48K)

- Stability: no shutdown, 0 preemptions, swap +0 GB, lowest GPU frequency 2,457 MHz (Spark 1) and 2,398 MHz (Spark 2).
- ACPI maximum: 90.9 °C on Spark 1 (threshold 90, 4 readings out of 2,883), 81.1 °C on Spark 2.
- Drift +253% and 9.9% errors (client timeouts): the load is well beyond capacity, the duo is saturated from start to end. 1st hour: TTFT p50 88 s, 45 tok/s total. Hours 2 to 8: TTFT p50 93 to 157 s, 17 to 23 tok/s total.
- Errors arrive in bursts every 60 min (minutes 70, 130, 190…): a periodic effect to explain.

Go / no-go (14/12): NO-GO, 9 ✅, 5 ❌, 1 ⏳. The ❌: code-agent knee at 4 sessions, TTFT p95 296 s at 30 devs, rerank p95 8.6 s at 32 in parallel, endurance, greedy key.

### Public benchmarks (harness fixed on 30/11, output budget 131,072 tokens)

| Measure | Before (November) | December |
|---|---|---|
| Speed, TTFT p95 at 1 / 8 / 16 / 32 clients | 1.7 s / 3.8 s (13/11); 36 s / 94 s / 243 s at 8 / 16 / 32 (24/11) | 0.85 s / 3.7 s / 7.0 s / 60 s |
| Total throughput at 16 clients | 70 tok/s (24/11) | 164 tok/s |
| IFEval (prompt / instruction strict) | 89.6 / 90.8 and 91.1 | 90.8 / 91.8 |
| HumanEval / HumanEval+ | 93.3 / 90.9 | 93.9 / 92.1 |
| MBPP / MBPP+ | 94.2 / 82.0 | 95.5 / 82.8 |
| MMLU-Pro / GPQA Diamond | 86.1 / 81 (30/11) | not rerun |

The duo tuning does not change the model's answers: quality scores are identical within noise, and speed under load is much better.

Aider polyglot: 51 exercises out of 225 in 12 h (about 79 min per exercise). On the 38 exercises completed in both November and December, the 2nd-attempt pass rate goes from 58% (16K budget, about 31 min per exercise) to 92% (131K budget, about 66 min per exercise). The gain comes from the output budget: with 16K, the model's reasoning was cut off.

## Takeaways

- The duo holds up over time and the network is stable. Realistic capacity is 4 to 8 simultaneous developers, not 20 to 30.
- The startup probe threshold should go from 28 to 30 tok/s (p95) to rule out the half-slow state.
- The output budget (`max_tokens`) weighs heavily on the quality of hard tasks and on load: to be chosen for the developers' tools and LiteLLM.
- To do: explain the hourly error bursts in the endurance run; redo phase 0 after a few weeks of service; finish Aider (174 exercises, about 40 h) on an upcoming weekend.
- Full archive (logs, probes, network diagnosis of 9/12): `~/reference-duo-20261210.tar.gz` on Spark 1, outside the repository.

## Links

- Issue #32 (network), PR #41 (startup probe and reference protocol), PR #43 (reference profile).
- [processus/plan-tests-charge.md](../processus/plan-tests-charge.md), [processus/benchmark-modeles.md](../processus/benchmark-modeles.md).
