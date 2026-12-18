> **Date**: 2026-12-14 · **Author**: Antonin (drafted with Claude) · **Status**: up to date
>
> Snapshot of the working log "Spark duo: network diagnosis and vLLM tuning", exported on 14/12/2026 to keep the history in the repository. The raw results of the reference campaign are archived outside the repository (public repository).

# Spark duo: network diagnosis and vLLM tuning

Dec 10, 2026 · @Antonin

## Status

The network between the two Sparks is validated (NCCL 22.9 GB/s, target 20.6–24) and the vLLM config is ready for the baseline: `MAX_SEQS=16`, KV cache fixed at 12 GiB per GPU (959,120 tokens), `max-num-batched-tokens` 8192, standard loading. Two measurement problems must be handled in the baseline protocol: a single client's speed changes per vLLM startup, and 3-minute load runs are too noisy to compare settings.

**11 Dec:** the first reference campaign (10 Dec, 18:03–21:56, after a reboot) ran clean: fast start on the first try, all phases done, 0 errors. Phase 1 is 2 to 6× better than on 9 Dec. Verdict still NO-GO (9 pass, 5 fail), now limited by per-client speed at 8+ clients, KV memory at 16 × 64K, rerank and RAG recall. See [Reference campaign 1](#reference-campaign-1-10-dec).

- **Network (phase 0):** passing since 9 Dec; link held overnight and all of 10 Dec (112 Gb/s per half with the model loaded). vLLM uses both cable halves.
- **Kept on 10 Dec:** `MAX_SEQS=16` (2–5× total throughput from 4 clients vs 8), fixed KV cache 12 GiB (+56 %, same size at every boot).
- **Tried and dropped:** `--load-format b12x` (refused with expert parallel), core pinning (no effect). Mamba prefix-cache "align" mode is already on by default.
- **Inconclusive:** `max-num-batched-tokens` 4096 vs 8192 (difference smaller than the noise).
- **Bimodal startups:** single client \~24 or \~30 tok/s depending on the vLLM startup, cause unknown (not memory, GPU clocks, NCCL or CPU cores).
- **Noise:** 3-minute levels (4–24 requests) give ±30 % or more under load; use ≥ 10-minute levels or repeats.
- **Still NO-GO:** 32K TTFT target (3 s), fewer than 10 developers within SLO, rerank latency, RAG recall@5 (6 questions only).

## Phase 0: expected vs measured

After the reboot on 9 Dec, every network figure matches published two-Spark setups.

| Measure | Expected (2 Sparks, 1 cable) | Before (3–9 Dec) | After reboot (9 Dec) |
| --- | --- | --- | --- |
| `ib_write_bw`, one half (1 MiB, 4 QPs) | 98–109 Gb/s \[1\]\[2\] | 9.5 Gb/s (9 Dec, degraded) | 111.9 Gb/s |
| `ib_write_bw`, both halves at once | \~196 Gb/s \[2\] | 19.6 Gb/s | 196 Gb/s |
| NCCL busbw, one card | 13.2–13.5 GB/s \[2\]\[3\] | 1.4 GB/s | 13.0 GB/s |
| NCCL busbw, two cards | 20.6–24 GB/s; NVIDIA script minimum 175 Gb/s \[3\]\[4\] | 2.9–3.0 GB/s | 22.7–22.9 GB/s |
| NCCL latency, 8 bytes | \~29.5 µs \[1\] | 26–123 µs | 27–35 µs |
| Decode, 1 client | Nemotron Super \~25–26 tok/s \[5\]; Qwen3.8-Flash-Next \~30 (estimate) | 21–27 tok/s | 29 tok/s |

NVIDIA's NCCL playbook publishes no target figure; its cluster setup script's 175 Gb/s minimum is the closest official number. GPU Direct RDMA stays disabled on GB10, including in the 20+ GB/s references, so it is not a cause.

Sources: \[1\] [Sangiorgi, RoCE validation](https://contact.alessandrosangiorgi.net/posts/dgx-spark-roce-link-validation/) · \[2\] [route179 benchmark](https://route179.dev/2026/07/21/dgx-spark-nccl-roce-benchmarking/) · \[3\] [NVIDIA forum, 3 GB/s to 20.6](https://forums.developer.nvidia.com/t/nccl-bandwidth-capped-at-3-gb-s-gpu-pcie-topology-reports-gen1-x1-on-dgx-spark-fe/366266) · \[4\] [NVIDIA forum, container NCCL 179.5 Gb/s](https://forums.developer.nvidia.com/t/container-native-multi-node-nccl-on-2x-dgx-spark-no-host-build-required-plus-an-rdma-gotcha-with-network-host/377290) · \[5\] [Dual Spark RoCE expectations](https://forums.developer.nvidia.com/t/dual-dgx-spark-roce-bandwidth-expectations/369673)

## Network diagnosis

The 3 GB/s NCCL ceiling came from a degraded machine state on Spark 1, not from the cable, firmware or NCCL settings; a full reboot of both Sparks fixed it. Which factor throttled the network card is unknown, because the reboot reset them all at once.

| Date | Event | Result |
| --- | --- | --- |
| 9 Dec, 16:12 | Full phase 0 rerun (3 NCCL trials) | All checks pass: 22.7–22.9 GB/s, 0.9 % spread |
| 9 Dec, 14:55 | Tests after reboot, duo stopped | 111.9 Gb/s per half, NCCL 22.9 GB/s, latency 28 µs |
| 9 Dec, 14:20 | Duo stopped cleanly, both Sparks powered off by hand | Spark 1 had been up 44 days |
| 9 Dec, 14:18 | Forgotten Aider benchmark found and stopped (`optimistic_perlman`) | 8 threads loading vLLM nonstop since 21 Nov |
| 9 Dec, 14:10 | Large-message `ib_write_bw` with duo running | Collapsed to \~10 Gb/s per half (108 the day before), 0 errors, 0 pauses; Spark 1 swap full (15/15 GB) |
| 8–9 Dec | Research against NVIDIA forums | Identical 3 GB/s cases; kernel 7.0.0-1019 advisory (workaround `kho=off`, already set) |
| 3–8 Dec | Phase 0 campaigns and NCCL tuning (issue #32) | Stuck at 2.7–3.0 GB/s whatever the NCCL setting; firmware 28.45.4028 OK |

Ruled out: cable, PCIe (Gen5 x4 on all four links), ConnectX-7 firmware, MTU, GID index, NCCL plugin/topology/channel settings, GPU clocks (2.4–2.5 GHz, no throttling), GPU Direct RDMA. Kernels stay 7.0.0-1019 (Spark 1) and 7.0.0-1024 (Spark 2), both with `kho=off`, CMA 0.

## Campaign of 9 Dec (phases 1–3)

With the link fixed, both cable halves in use and the Aider load gone, the duo ran about twice as fast as on 7 Dec, with 0 % errors; the report stays NO-GO on 32K targets and RAG.

| Measure | 7 Dec | 9 Dec | Target |
| --- | --- | --- | --- |
| Prefill | 1,300–1,700 tok/s | \~3,300 tok/s | — |
| 4K, 1 client: TTFT / speed | 3.1 s / 23 tok/s | 1.6 s / 29 tok/s | < 3 s / ≥ 20 tok/s |
| Total throughput at 4K | 77 tok/s | 111–113 tok/s (8–16 clients) | — |
| 32K TTFT, cold / cached | 23 s / 14.5 s | 9.6 s / 5.6 s | < 3 s cached |
| 64K TTFT, cold / cached | 37 s / 28 s | 19.8 s / 11.1 s | — |
| ITL p99 from 4 clients at 32K/64K | 4.3–6.4 s | \~2 s | — |
| Prefix cache reuse (≤ 8 clients) | 62–75 % | 74–84 % | — |
| Knee at 32K (sessions) | 0–1 | 0 | ≥ 15 |
| Phase 2, 10 devs: TTFT p95 / throughput | 51.4 s / 52 tok/s | 24.5 s / 73 tok/s | < 3 s |
| Phase 2, 45 devs: errors | 50 % | 0 % | < 0.5 % |
| Rerank p95, 1 / 32 parallel | 743 ms / 18.9 s | 320 ms / 5.3 s | < 500 ms |
| RAG recall@5 (6 questions) | 67 % | 67 % | ≥ 85 % |

The 7 Dec figures were measured with the throttled link and 8 extra Aider clients on vLLM. Phase 2 request counts are not comparable between the two dates (counting changed). Report: `bench/resultats/rapport-20261209-201551.md` on Spark 1.

## vLLM memory and KV cache

Each Spark measures its own KV budget at startup from the memory it sees free, and TP2 uses the smaller one; on 9 Dec Spark 2 got only 7.7 GiB against 12.1 GiB on Spark 1, so the pool was 615,299 tokens (2.35 sessions at 262K).

- **Why Spark 2 got less:** on GB10 the GPU shares the 121 GB of system RAM. vLLM counted 34.5 GiB as non-vLLM memory on Spark 2 (budget 82.75 GiB at 0.68, weights 38.47 GiB, activations 2.04 GiB, CUDA graphs 0.21 GiB). Spark 2 also had 21.6 GiB of model files in page cache vs 4.6 GiB on Spark 1. The result changes with memory state at each start.
- **The \~34 GB shared block:** owned by the vLLM worker itself (anonymous `/dev/zero` mapping: 33.9 GiB resident on Spark 1, 24.3 GiB on Spark 2). Not Ray, not `/dev/shm`. Either a host copy of the weights (recoverable) or the GPU's own allocations seen from the system side (not recoverable). Open, test with `--load-format`.
- **Fix applied 10 Dec:** `--kv-cache-memory` fixed at 12 GiB per GPU, giving 959,120 tokens (+56 %) and the same size at every boot.
- **Hybrid model detail:** attention + Mamba, so vLLM uses 800-token blocks; the prefix cache only reuses whole blocks, and each running request also holds a Mamba state.
- **Spark 1 swap:** 12–15 GB used right after vLLM loads, stable during the campaign. `swappiness` 60; changing it needs sudo.

## vLLM tuning log (10 Dec)

One change at a time, each with a short phase 1 run (3-minute levels, prefix-cache mode). Only `MAX_SEQS=16` gave a gain larger than the startup-to-startup noise; the table shows the 32K levels.

| Run | Setting | 1 client: speed | 4 clients: total | 8 clients: total | 16 clients: total | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 9 Dec campaign | KV auto (615k), MAX\_SEQS 8, 8192 | 29.3 tok/s | 56 tok/s | 83 tok/s | 24 tok/s | starting point |
| A | KV 12 GiB, MAX\_SEQS 8 | 22.6 | 11 | 20 | 16 | worse |
| B | KV 12 GiB, MAX\_SEQS 16 | 30.3 | 52.7 | 60.7 | 39.2 | kept (fast startup) |
| 3b | + max-num-batched-tokens 4096 | 23.6 | 44.0 | 47.1 | 33.0 | inconclusive |
| Base repeat | B config, new startup | 24.0 | 40.1 | 40.2 | 28.8 | slow startup |
| Pinned 1 | B + cpuset X925 cores | 26.4 | 52.6 | 41.8 | 24.7 | no clear effect |
| Pinned 2 | B + cpuset X925 cores | 29.0 | 40.4 | 40.6 | 26.9 | reverted |

b12x loading is not in the table: vLLM refused to start with it.

Same runs at 64K (tok/s):

| Run | 1 client: speed | 4 clients: total | 8 clients: total | 16 clients: total |
| --- | --- | --- | --- | --- |
| A (MAX\_SEQS 8) | 21.8 | 7 | 9 | 2 |
| B (MAX\_SEQS 16) | 30.2 | 30.5 | 21.1 | 13.9 |
| 3b (4096) | 16.8 | 20.1 | 15.6 | 31.8 |
| Base repeat | 23.1 | 10.9 | 15.5 | 29.6 |
| Pinned 1 | 23.2 | 15.2 | 16.0 | 29.4 |
| Pinned 2 | 30.1 | 10.3 | 12.3 | 22.9 |

Notes:

- Step 1 was disturbed (parallel requests at the start, colder prefix cache: 47–65 % reuse vs 78–84 %).
- 2a is clearly worse than the 9 Dec campaign at similar settings: performance seems to vary between vLLM restarts. To investigate before freezing a baseline.
- A/B result, decision: keep `MAX_SEQS=16`. At 64K (8 / 16): 1 client 12.8 / 10.9 s and 21.8 / 30.2 tok/s; 4 clients 54 / 30 s and 7 / 31 tok/s total; 16 clients 290 / 160 s, 2 / 14 tok/s, KV 56 / 97 % with no preemption. At 32K, 16 clients: 161 / 16 s, 16 / 39 tok/s. Knee with prefix cache: 1 session at 32K, 0 at 64K in both. Single-client speed does not depend on `MAX_SEQS`: \~22 tok/s appeared twice, each right after a vLLM restart, \~30 otherwise; suspect Spark 1 memory state at startup. Next: `--load-format`, then Mamba prefix-cache options, then `max-num-batched-tokens` 4096/2048.
- Spark 1 swap stable at 14.2–14.9 GB throughout; 0 preemptions.
- Step 2, `--load-format b12x`: refused at startup ("b12x loader supports Flash Next TP=1/2 only"; in practice it forbids `--enable-expert-parallel`, which the duo uses). Previous `.env` restored, duo back at 14:13 (959,120 KV tokens). Testing b12x without expert parallel would change two variables at once: not done.
- The \~35 GB shared block disappears when vLLM stops and comes back identical once the model loads (35.5 GB on Spark 1, 35.3 GB on Spark 2, 29 GB mapped in the worker). It comes from loading the model, not a growing leak; most likely the GPU's own memory seen as shared on unified memory. Spark 1 has 112 GB available with vLLM stopped.
- Step 3a, Mamba prefix-cache options: nothing to change. This vLLM already sets Mamba cache mode to "align" by default when the prefix cache is on; prefix hits are 70–93 % in the bench.
- Step 3b, `max-num-batched-tokens` 4096 (from 8192): worse, not kept. Total throughput 15–35 % lower almost everywhere (32K, 8 clients: 60.7 → 47.1 tok/s) and ITL p99 doubled (32K, 8 clients: 0.50 → 1.07 s); only 64K × 16 clients improved. 2048 not tested (same direction). Back to 8192, plus a repeat run of the base config to measure restart-to-restart variation (single client fell to \~23 tok/s again after this restart; startup memory identical, vLLM threads on the X925 big cores).
- Correction after a repeat run of the base config (8192, MAX\_SEQS 16, KV 12 GiB): this morning's run B was a "fast" startup, not the norm. Same config, two startups: single client 30.3 vs 24.0 tok/s, 32K × 8 clients 60.7 vs 40.2 tok/s total, 64K × 4 clients 30.5 vs 10.9 tok/s. Against the slow base, 4096 is equal or better on 7 of 8 levels, so the 4096 verdict is inconclusive; 8192 kept for lack of proof. The 8 vs 16 result stands (2–5× under load, beyond the noise).
- Restart variation: 1 fast startup out of 4 today (plus last night's campaign right after the reboot). Ruled out: startup memory, GPU clocks (2.4 GHz, no throttling), NCCL config (both halves, same channels and CUDA graphs), Spark 1 thread placement. Remaining lead: on Spark 2 the vLLM worker spends \~13 % of its time on the small A725 cores.
- Config in service at end of day: `MAX_SEQS=16`, `--kv-cache-memory` 12 GiB (959,120 tokens), `max-num-batched-tokens` 8192, standard loading. Data: `/data/ws/diag-reseau-20261209/tuning-20261210/` on Spark 1.
- Core pinning (cpuset 5–9,15–19, X925 cores, verified with taskset on both Sparks), 2 startups: single client 26.4 / 23.2 tok/s (32K / 64K) on the first, 29.0 / 30.1 on the second. Pinning does not remove the single-client gap, so CPU placement is not the cause. Reverted (compose restored from `.bak-20261210-cpuset`), duo back at 17:15.
- Load results do not follow the fast/slow mode (fast second pinned startup: still 40 tok/s at 4 and 8 clients vs 53 / 61 in run B). With 3-minute levels (4–24 requests), the p95 is close to the slowest request: short runs carry ±30 % noise or more under load. Comparing settings under load needs ≥ 10-minute levels or repeats.
- Conclusions for the baseline: single-client speed is bimodal (\~24 vs \~30 tok/s) per startup, cause unknown (not memory, GPU clocks, NCCL or CPU cores). Start each campaign with a 1-minute single-client 4K probe and restart vLLM if below 27 tok/s; use long levels. 4096 vs 8192 and b12x without expert parallel are worth redoing only with that protocol.

## Bench reference protocol

The bench gets a startup probe and a `--protocole reference` campaign option so that two campaigns (current setup vs annex server) start from the same vLLM state and give stable numbers. Without the option, the campaign runs exactly as before.

|  | Default campaign | `--protocole reference` |
| --- | --- | --- |
| Startup check | none | probe: 3 min, 1 client, 32K, direct to vLLM; "slow" if p95 speed < 28 tok/s → restart vLLM (Spark 2 ray-worker, then vllm, \~10 min), at most 2 times; still slow → campaign continues, report flagged "results not comparable" |
| Phase 1, cache mode | 1, 2, 4, 6, 8, 12, 16 clients, 3 min each | 1, 4, 8, 16 clients, 10 min each |
| Phase 1, cold mode | same 7 levels, 3 min | 1 client only, 10 min |
| Lengths | 4K, 32K, 64K | unchanged |
| Phase 2 | 15-min levels | unchanged |
| Phase 1 duration | \~2.6 h | \~2.5 h |

- **Why the probe uses p95:** in a slow startup only part of the requests slow down. The median stays near 27–28 tok/s, but p95 drops to 22–26 tok/s (fast startups: 29–30). Checked on the 7 runs of 9–10 Dec; on the vLLM running at 17:40 on 10 Dec it measured 23.1 tok/s and answered "slow".
- **Why 10-minute levels:** about 3 times more requests per level, so p95 no longer hinges on one or two requests. Trade-off: no 2, 6 or 12-client points, so the knee is located less finely ("between 4 and 8").
- **Command** (Spark 1): `python3 -m bench campagne --profil spark --protocole reference --phases 0-3,6`; also `python3 -m bench demarrage` runs the probe alone.
- **Code:** branch `feat/bench-sonde-paliers-longs` (from `bench-tests-charge`), 2 commits, 20 of 20 bench tests pass; documented in `bench/README.md`, section "Reference protocol: comparing two architectures".

## Reference campaign 1 (10 Dec)

Run with `--protocole reference --phases 0-3,6` right after rebooting both Sparks. Config: MAX\_SEQS 16, KV 12 GiB (959,120 tokens), batched 8192, both cable halves, standard loading. Started 18:03, ended 21:56 (3 h 54). 0 errors, 0 OOM, no "not comparable" flag.

- **Phase 0:** NCCL 22.9–23.0 GB/s over 3 runs (0.6 % spread), latency 23–32 µs, ib\_write\_bw 109 Gb/s, 0 loss. About 8,600 pause frames in total, with no visible effect.
- **Startup check:** fast on the first try, 32.5 tok/s p95 (median 32.6), TTFT 0.9 s, no restart.

### Phase 1, model alone (10-minute levels, cached prompts)

| 32K | TTFT p95 | tok/s per client | Total tok/s |
| --- | --- | --- | --- |
| 1 client | 0.8 s (9 Dec: 5.6) | 32.4 (29.3) | 30 |
| 4 clients | 1.4 s (11.8) | 22.8 (13.1) | 79 (56) |
| 8 clients | 2.5 s (8.5) | 16.3 (11.6) | 113 (83) |
| 16 clients | 7.1 s (147) | 5.8 (6.4) | 136 (24) |

- **4K:** 1 client 0.7 s and 32.6 tok/s; 16 clients 5.5 s and 173 tok/s total (88 on 9 Dec).
- **64K:** holds up to 8 clients (TTFT p95 2.4 s, 94 tok/s total, vs 95 s and 27 on 9 Dec). At 16 clients it collapses (TTFT 227 s, 15 tok/s) because 16 × 64K = 1.02 M tokens, more than the 959k-token KV pool.
- **Cold prompts (1 client):** TTFT 1.2 s at 4K, 8.0 s at 32K (9.6), 15.8 s at 64K (19.8).
- **Knee:** 4 sessions at 32K (0 on 9 Dec). The limit is no longer TTFT but per-client speed: at 8 clients each gets 16 tok/s, under the 20 tok/s target.

### Phase 2, realistic load (virtual devs through LiteLLM, 10K–80K contexts)

| Devs | TTFT p95 (9 Dec) | Note |
| --- | --- | --- |
| 10 | 19.6 s (24.5) | p50 2.1 s, 85 tok/s total |
| 20 | 82 s (194) | p50 33 s (132) |
| 30 | 182 s (247) |  |
| 45 | 382 s (393) |  |

0 % errors, 0 preemptions, LiteLLM overhead 5.9 ms. Fewer than 10 devs stay within the targets: total throughput caps around 47 tok/s from 20 devs, because very long contexts (up to 80K) saturate the KV cache and prefill.

### Phase 3 RAG and phase 6 limits

- **RAG (unchanged):** rerank p95 254 ms at 1 request, 1.4 s at 8, 5.2 s at 32; vector search 45 ms. Recall@5 67 % with or without the reranker, on only 6 placeholder questions.
- **Limits:** all pass. The greedy key gets 18 refusals (429) while the control key keeps 27 tok/s; a too-long prompt returns 400; a request without max\_tokens is capped at 1,214 tokens; 0 % malformed tool calls.

### Verdict

NO-GO, 9 pass and 5 fail. Blocking: knee (4 sessions vs 15 target), cached TTFT under load (182 s at 30 devs vs 3 s), rerank (5.2 s vs 0.5 s), recall@5 (67 % vs 85 %). The report's "endurance" (fail) and "failures" (pass) lines reuse older results, since those phases did not run this time.

What it means: yesterday's tuning plus a fast start transforms phase 1, and the duo now serves 4 to 8 code-agent sessions at 32K with a first token in 1 to 2.5 s. What remains is structural: per-client speed below 20 tok/s from 8 clients, and KV memory at 16 × 64K. These are exactly what the annex server should improve (more KV on Spark 1, reranker off the GPU).

Files on Spark 1, in `/data/ws/ia-locale-duo/bench/resultats/`: report `rapport-20261210-215641.md`; JSON `campagne-`20261210-215641, `demarrage-20261210-181458`, `reseau-20261210-180456`, `capacite-20261210-204924`, `charge-20261210-215130`, `rag-20261210-205405`, `limites-20261210-215639`. Log `~/campagne-reference-20261210.log`.

## RAG re-measure and question set (11 Dec)

The 10 Dec rerank figures (p95 5.2 s at 32 concurrent, recall@5 67 %) were pessimistic for two reasons. The bench reranked 50 candidates while the real tool (`rechercher_docs`) reranks 20, and recall used 6 questions about the fictional NORME-DEV-001 only.

- **Questions:** 28 French questions on the GlobalPlatform Card Specification v2.3.1 (public release, public licence), each checked against its PDF page. The ISO 7816 / 14443 files and the course slides are not used (non-public licences). Merged via [PR #42](https://github.com/Ameno1215/localIA/pull/42) (branch `feat/bench-questions-rag`); the 6 old questions are kept in `questions_rag_exemple.jsonl`.
- **Recall@5:** 93 % with the reranker (26/28), 82 % without (23/28). One of the two misses is a loosely targeted question, so about 96 % in practice.
- **Rerank latency at 20 candidates, p95:** 114 ms at 1 search, 300 ms at 4, 586 ms at 8, 2.1 s at 32 (50 candidates: 254 ms, 1.4 s at 8, 5.2 s at 32). The 0.5 s target holds up to about 8 simultaneous searches.
- **Open decision:** align the bench with real usage (20 candidates, judge the target at 8 concurrent, report 32 as stress). Not done yet, Antonin's call.
- **Corpus note:** the real PDFs sit in `/data/ws/ia-locale/docs-internes` (old setup) and now also in `ia-locale-duo/docs-internes`; `.gitignore` keeps licensed PDFs out of git.
- **Git:** Spark 1 now pushes over SSH with a repo deploy key. The startup-check and reference-protocol code was merged via [PR #41](https://github.com/Ameno1215/localIA/pull/41). Result file `rag-20261211-095237.json`.

## Reference frozen in git and ready for the annex server (11 Dec)

- **Archive:** the 10 Dec reference results (campaign, startup check, network, capacity, load, RAG, limits JSON, go/no-go report, full log, Docker logs) and this morning's RAG measure are copied on Spark 1 to `/data/ws/reference-duo-20261210/`, with a README of the exact config (commits, vLLM image, `VLLM_*` and `DUO_*` settings without keys, MTU 9000). Kept out of git on purpose: `bench/resultats/` is ignored and the repo is public.
- **Versioned reference config ([PR #43](https://github.com/Ameno1215/localIA/pull/43)):** the duo profile `qwen3.8-flash-next-nvfp4-duo.env` now has `MAX_SEQS=16` and `--kv-cache-memory 12884901888`. New `config/references/duo-20261210.env` is a copy of Spark 1's `.env` during the campaign, with the 5 secrets and the hostname replaced by `CHANGE_ME` (public repo).
- **Merged into `spark-duo` (11 Dec):** #23 (bench, including the startup check from #41 and the 28 RAG questions from #42), #29 (network: MTU 9000, `DUO_BACKEND`, cable check script) and #43. Tests 20/20.
- **Sparks switched:** Spark 1 and Spark 2 are both on `spark-duo` (`354817f`), no container restarted, vLLM healthy. The local branch `essai-reseau` on Spark 1 holds nothing unique and can be deleted.
- **Annex branch refreshed:** `spark-duo` merged into `feat/annex-server` (`09b554b`, no conflicts, tests 20/20). [PR #27](https://github.com/Ameno1215/localIA/pull/27) is up to date but still untested on hardware.
- **Annex test plan (SERVEUR-ANNEXE.md, section 13):** same campaign, same protocol (`--protocole reference`, phases 1–3 and 6) from the server with the `serveur` bench profile. Three runs, one change at a time: **A** everything on Spark 1 (done, the reference), **B** annex server with identical vLLM settings (measures the cost of the network and of CPU RAG), **C** annex server with a larger KV cache (measures the gain of the freed memory). Step 13.1 can start now, with nothing changed on the Sparks: set up the server, index the same documents, and run phase 3 (RAG) there to see the CPU reranker before any cutover.
- **To compare against A (32K, cached):** 1 client 32.4 tok/s and TTFT p95 0.8 s; 8 clients 113 tok/s total and TTFT p95 2.5 s.
- **Still open:** retarget #25 and #26 to `spark-duo`, align #30's benchmark-process page with `docs/processus/`, delete the duplicate branches on GitHub, a second identical reference run to measure the spread, the 8-hour endurance run, and the server machine's details (not given yet).

## Weekend queue, 11–14 Dec

Antonin freed the duo from Friday 16:00 to Monday. One queue on Spark 1, one step at a time, same vLLM config as the reference. It stopped once on Saturday 08:38 on a false alarm (per-step time limits too short for the 131k-token budget, and a timed-out step left its container running, so two steps overlapped for 3 h); fixed and restarted Sunday 10:54, finished Monday 07:09 with no unplanned vLLM restart.

### Second reference campaign (Fri 16:00–19:58)

The startup check passed only just (28.1 tok/s p95 for a 28 threshold) and the whole run was slower than the first, so it is **not** a good measure of run-to-run spread. 32K cached, TTFT p95 / total: 1 client 1.2 s / 27 tok/s (run 1: 0.8 s / 30), 8 clients 4.2 s / 104 (2.5 s / 113), 16 clients 12.3 s / 124 (7.1 s / 136). 64K with 4 clients: 38 s (1.4 s). Phase 2 p95: 10 devs 29.5 s (19.6), 30 devs 291 s (182). Recall@5 93 % (same). Verdict NO-GO 9/5, as run 1. Conclusion: raise the probe threshold to about 30 tok/s (used from Sunday on). Report `rapport-20261211-195755.md`.

Also seen on Friday 15:54: a vLLM that had been fast at startup tested slow (24.9 tok/s p95) after \~22 h of service without restart, so the slow mode can appear while running, not only at startup.

### Public benchmarks (fixed harness, 131,072-token output budget)

| Family | Now | Before (Nov) |
| --- | --- | --- |
| Speed, TTFT p95 at 1 / 8 / 16 / 32 clients | 0.85 s / 3.7 s / 7.0 s / 60 s | 1.7 s / 3.8 s (13 Nov, 36 s on 24 Nov) / 94 s / 243 s |
| Speed, total at 16 clients | 164 tok/s | 70 tok/s |
| IFEval (strict / loose) | 90.8 / 91.8 | 89.6 / 90.8, 91.1 |
| HumanEval / HumanEval+ | 93.9 / 92.1 | 93.3 / 90.9 |
| MBPP / MBPP+ | 95.5 / 82.8 | 94.2 / 82.0 |
| Aider Polyglot | 51 of 225 tasks in 12 h: pass@1 54.9 %, not comparable | 50.3 % (161 tasks, 16k budget) |

Quality scores are unchanged within noise, as expected (our changes only affect speed). Speed under load is far better than in November. Aider needs \~79 min per task at the 131k budget: a full run would take \~40 h more (resume) or a full run at 32k budget (\~12 h). MMLU-Pro 86.1 and GPQA 81 (30 Nov, after the harness fix) remain valid. Results in `/data/ws/benchmarks/resultats/2026-12-1*`.

### 8-hour endurance (Sun 23:07 → Mon 07:09, 21 virtual devs, \~48K average context)

After a vLLM restart and a fast startup check (30.5 tok/s p95, threshold 30).

- **Holds:** 8 h with no crash, no gap in the probes, 0 preemptions, swap +0.0 GB on both Sparks, lowest available memory 11 GB (Spark 1) and 21 GB (Spark 2). GPU clock never below 2,398 MHz (threshold 1,400): no thermal throttling.
- **Fails the go/no-go:** Spark 1 ACPI peak 90.9 °C vs a 90 °C threshold (4 readings of 2,883 above 90; Spark 2 peak 81.1 °C). Drift +253 %, but this reflects saturation, not wear: 21 devs is far beyond the \~4 sessions the duo holds at 32K. First hour TTFT p50 88 s, \~2.2 tok/s per client, 45 tok/s total; hours 2–8 TTFT p50 93–157 s, p95 up to 366 s, 17–23 tok/s total. Errors 9.9 % (138 of 1,393), all client-side timeouts, in bursts every 60 minutes (minutes 70, 130, 190…) with almost none in between: looks periodic (virtual dev sessions ending or a client timeout), to investigate. Previous endurance: +139 % drift, 20.8 % errors.
- Files: `rapport-20261214-070928.md`, `endurance-20261214-070924.json`, `thermique-20261214-070928.json`.

### Updated verdict

NO-GO, 9 pass / 5 fail / 1 pending: code-agent knee at 4 sessions, TTFT p95 296 s at 30 devs, rerank p95 at 32 concurrent, endurance, and the greedy-key line. The model and the installation hold the distance, but the realistic capacity of the duo is about 4 to 8 simultaneous developers, not 20 to 30.

### Aider, like for like, and what the token budget is

The 12 h cap scores only the tasks the model finishes quickly, so the 51 finished tasks flatter the result. On the **38 tasks finished in both runs**: November (16,384-token output budget) 11 solved first try and 22 by the second try, **58 %**, about 31 min per task; this weekend (131,072-token budget) 20 first try and 35 by the second, **92 %**, about 66 min per task. The gain of 34 points comes from the larger budget, not from the speed settings. The model is a reasoning model and its thinking counts against the per-answer `max_tokens` budget, so in November part of the answers were cut mid-thought. Most answers stop well before any cap (half of the HumanEval answers are under 700 tokens). The budget is set by the developer's tool (or by LiteLLM), not by vLLM, so the cap used in daily work is a trade-off between answer quality on hard tasks and how long the duo is occupied. A full Aider score needs the 174 remaining tasks at 131k (about 40 h at 8 in parallel): a weekend job.

### Archive and issue #32 (14 Dec)

- The reference archive on Spark 1 (`~/reference-duo-20261210.tar.gz`, 5.2 MB) now also holds the 11 Dec network pass, the 9 Dec network diagnostic, the second campaign, the weekend results and the public benchmarks, with an updated README. It is kept off the public repository.
- Network phase 0 passed twice in full (10 and 11 Dec): NCCL 22.6 to 23.0 GB/s, ib\_write\_bw 109 Gb/s, 0 loss, plus the 9 Dec diagnostic runs. Issue #32 is closed with these findings. Still worth doing: a phase 0 re-check after a few weeks of uptime (the 9 Dec degradation appeared after 44 days) and a test of the link between the annex server and the Sparks when the server is ready.

## Plan to the annex server comparison

Freeze an unthrottled vLLM config first, then measure the current architecture and the annex server with the same campaign and the same vLLM settings.

1. Done 10 Dec: tuning. Config kept: `MAX_SEQS=16`, KV 12 GiB, 8192.
2. Add to the bench: a 1-minute single-client 4K probe right after vLLM starts (restart vLLM if below 27 tok/s), and levels of at least 10 minutes (or repeats) for load phases.
3. Baseline campaign "duo reference": reboot both Sparks, then phases 0–3 + 6 with the long levels, ideally twice to see the spread. Freeze both `.env` files, bench commit, vLLM and model versions with the report.
4. 8-hour endurance the following night, to check the link and memory don't degrade over time.
5. Annex server (PR #27, untested on hardware): same campaign, same vLLM config, to isolate the effect of moving the services off.
6. One more run giving the memory freed on Spark 1 to the KV cache, to show the server's real gain separately.
7. Optional, with the long protocol: redo 4096 vs 8192 and b12x without expert parallel; look for the cause of bimodal startups.

Not fixed before comparing: the 3 s target at 32K, reranker placement and RAG recall (needs \~20 real questions; today's 67 % is on 6). They are measured as they are on both sides.

## Changes made and raw data

| Date | Change | Where |
| --- | --- | --- |
| 10 Dec | Core pinning tried, then reverted | compose files restored from `.bak-20261210-cpuset` |
| 10 Dec | `--load-format b12x` tried, then reverted | `.env` restored from `.env.bak-20261210-etape2` |
| 10 Dec | `max-num-batched-tokens` 4096 tried, back to 8192 | `.env` identical to `.env.bak-20261210-etape3b` |
| 10 Dec | `VLLM_MAX_SEQS=16`, `--kv-cache-memory` 12 GiB per GPU (kept) | ia-locale-duo `.env`, backup `.env.bak-20261210` |
| 9 Dec | Bench restart step uses `docker compose up -d` instead of `start` | branch `bench-tests-charge`, commit [51e8359](https://github.com/Ameno1215/localIA/commit/51e8359) |
| 9 Dec | `DUO_HCA=rocep1s0f0,roceP2p1s0f0` (vLLM on both cable halves) | `.env` on both Sparks, backups `.env.bak-20261209` |
| 9 Dec | Aider benchmark container stopped (results kept, 187 files) | Spark 1, `ws/benchmarks/aider/2026-11-21-01-50-40--…` |
| 9 Dec | Both Sparks rebooted by hand | — |

Raw data on Spark 1: `/data/ws/diag-reseau-20261209/` (diagnosis, after-reboot tests, campaign memory log), `bench/resultats/reseau-20261209-161214.json` (phase 0), `bench/resultats/rapport-20261209-201551.md` (campaign). Tracking issues: [#32 network](https://github.com/Ameno1215/localIA/issues/32), [#33 capacity](https://github.com/Ameno1215/localIA/issues/33).
