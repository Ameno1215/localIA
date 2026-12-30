# Load and limit test plan: 4 DGX Sparks (vLLM + LiteLLM + OpenCode)

> **Date**: 2026-11-09 (original plan), added to the repository on 2026-11-20 · **Author**: Tim · **Status**: up to date, being run at stage 2

Detail of **stage 2** of the [benchmark process](benchmark-modeles.md). Phases 0 to 6, plus a phase 7 of quality with OpenCode, are automated by the `bench/` suite ([PR #23](https://github.com/Ameno1215/localIA/pull/23)). Adapted from Tim's plan; figures taken from published measurements keep their source (links at the bottom of the page).

## Context

The goal is to find, for each model and for the 4 Sparks as a whole, the load at which developers start to feel it, **before they feel it**. With 30 OpenCode users, the first limit reached is almost never the raw throughput in tokens per second. In order, we first hit the **KV cache capacity** with the long agent contexts, then the **temperature** during long runs, then **a user whose swarm of agents starves the others**.

The plan assumes a type-B split (see [configuration families](benchmark-modeles.md#the-configuration-families)) with three roles exposed by LiteLLM:

| Role | Example model | Where |
|---|---|---|
| `code-agent` | Large agent model at TP=2 (DeepSeek-V4-Flash in the examples) | Spark 1 and 2 |
| `fast` | Qwen3.6-35B-A3B | Spark 3 |
| `vision` | Qwen3.8-27B, plus the RAG embeddings and reranker | Spark 4 |

The phases also apply to the other families: just replace the roles with those of the configuration being tested.

## Proposed service objectives

To use at the start, then adjust after a week of real use.

| Measure | Target (p95) | Why |
|---|---|---|
| First token (TTFT), prefix cached (next turn) | < 3 s | OpenCode resends the whole conversation; with the prefix cache, only the new part is prefilled |
| First token, cold 64k-token prompt | < 45 s | First turn on a large repository or a datasheet excerpt; prefill runs from ~1,900 to 6,000 tokens/s depending on the model |
| Generation speed per request (TPOT) | ≥ 20 tok/s on `code-agent`, ≥ 50 tok/s on `fast` | Below ~20 tok/s, an agent loop of more than 20 steps becomes painful |
| Inter-token latency (ITL) p99 | < 150 ms | Spikes reveal preemptions and scheduler blocking |
| Error rate | < 0.5% | Timeouts, 429s, out-of-memory and malformed tool calls included |
| Queue wait time | ≈ 0 most of the day | A queue that does not drain = a saturated model |

Load assumption: 10 to 15 agent sessions active at the same time on a normal day, more than 30 at peaks (sub-agents can double this number). The tests below are sized for this.

## The limits, layer by layer

Each layer has one or two indicators that say it is approaching its limit. These are what we monitor, **not CPU or GPU utilization**, which is close to 100% on a healthy inference server.

| Layer | What runs out | Indicator | Warning sign |
|---|---|---|---|
| vLLM: KV cache | Room for long simultaneous contexts | `vllm:kv_cache_usage_perc`, `rate(vllm:num_preemptions_total)` | Usage > 0.90 continuously, or any preemption under normal load |
| vLLM: scheduler | Simultaneous sequences, compute | `vllm:num_requests_waiting`, `vllm:request_queue_time_seconds` | Requests waiting for more than a few minutes; p95 wait > 1 s |
| vLLM: latency | Per-request speed when batching | `vllm:time_to_first_token_seconds`, `vllm:inter_token_latency_seconds`, `vllm:e2e_request_latency_seconds` | p95 TPOT below the objective; p99 ITL spikes |
| vLLM: prefix cache | Prefill saved | `vllm:prefix_cache_hits_total` / `vllm:prefix_cache_queries_total` | Rate < 50% on OpenCode traffic (it should be high: system prompt and history repeat) |
| vLLM: speculative decoding | Acceptance of proposed tokens | `vllm:spec_decode_num_accepted_tokens_total` relative to proposed tokens | Acceptance dropping under load; speculation can cost at high batching |
| Context length | `--max-model-len` | 400 "maximum context length" errors in the LiteLLM logs | Any, outside OpenCode's compaction |
| Unified memory | 128 GB shared between CPU, GPU and page cache | `free -g` / `MemAvailable`, swap-ins, OOM-killer logs (not `nvidia-smi`, which shows "Not Supported" or misleading values on GB10) | `MemAvailable` < 5 GB; any swap activity |
| Temperature and power | Frequency held over time | SM frequency under load, power, ACPI thermal zones in `/sys/class/thermal` | Frequency < 1,400 MHz under load; ACPI zone > 90 °C; `nvidia-smi` can underestimate by 8 to 15 °C |
| Network (TP pairs) | RoCE throughput and latency | NCCL `all_reduce_perf` bandwidth, `ethtool -S` pause/drop counters, MTU | Throughput far below the link; drops or PFC pauses rising during load |
| LiteLLM | Proxy workers, Postgres, rate limits | `litellm_overhead_latency_metric` or `x-litellm-overhead-duration-ms` header, `litellm_proxy_failed_requests_metric`, `litellm_deployment_cooled_down` | p95 overhead > 50 ms; any failed request; deployments put on hold |
| Fairness between users | One developer's swarm of agents | In-flight requests per virtual key | A key occupying more than 30% of a model's slots |
| RAG | Embedding, rerank and vector search latency | p95 of `/v1/embeddings` and `/rerank`, p95 of vector database queries | Rerank p95 > 500 ms for 50 candidates; search p95 > 200 ms |
| Storage | Model load time after a restart | Time between `vllm serve` and "ready" | Several minutes (560 s seen on NFS) = a long outage at each crash |

## The KV cache: the first wall

It is the KV cache reserve, not throughput, that caps the number of OpenCode sessions a model holds at the same time. For example, at 64k tokens per session, DeepSeek-V4-Flash on 2 Sparks holds about 17 before vLLM starts preempting.

Calculation rule: **simultaneous sessions ≈ KV reserve (in tokens) ÷ average context per session**. vLLM prints the reserve at startup (`GPU KV cache size: N tokens` and `Maximum concurrency for X tokens per request`): read it there, with your own options.

| Model and split | KV reserve (published measurements) | Sessions at 32k | at 64k | at 128k |
|---|---|---|---|---|
| [DeepSeek-V4-Flash, 2 Sparks TP=2, FP8 KV](https://github.com/elsung/dgx-spark-deepseek-v4-flash) | ~1.1 M tokens | ~34 | ~17 | ~8 |
| [Qwen3.8-Flash-Next, 2 Sparks SGLang TP=2](https://huggingface.co/pocharlies/Qwen3.8-Flash-Next) | 0.37 to 1.37 M tokens depending on the memory fraction | 11 to 42 | 6 to 21 | 3 to 10 |
| [Qwen3.8-Flash-Next, 1 Spark vLLM](https://github.com/blazux/qwen3.8-Flash-DGX/wiki) | ~0.58 to 0.63 M tokens | ~18 | ~9 | ~4 |
| [GLM-5.3-Flash, 4 Sparks TP=4](https://huggingface.co/LibertAIDAI/GLM-5.3-Flash-NVFP4/discussions/5) | ~6.3 M tokens | ~190 | ~95 | ~48 |

What we do with it:

- Measure the real average context in the LiteLLM logs after a week (prompt tokens per request on `code-agent`). OpenCode sessions on firmware repositories often run between 30 and 80k.
- The prefix cache shares identical blocks (system prompt, tool definitions): the real capacity is slightly higher than the division above.
- If the reserve is too small: `--kv-cache-dtype fp8`, raise `--gpu-memory-utilization` with care (the unified memory is shared with the system), cap `--max-model-len` at what OpenCode really needs, and limit the number of parallel requests per key in LiteLLM.

## The test phases

Run the phases in order: each eliminates a cause of error for the next. This way, a latency problem in phase 2 cannot come from a bad cable or an overheating Spark.

```mermaid
flowchart LR
    p0["Phase 0<br/>Machines and network<br/>½ day"] --> p1["Phase 1<br/>Capacity per model<br/>1 day per model"]
    p1 --> p2["Phase 2<br/>Realistic load<br/>via LiteLLM<br/>1 to 2 days"]
    p2 --> p3["Phase 3<br/>RAG under load<br/>½ day"]
    p3 --> p4["Phase 4<br/>Endurance and temperature<br/>1 night + 1 hot day"]
    p4 --> p5["Phase 5<br/>Failures and recovery<br/>½ day"]
    p5 --> p6["Phase 6<br/>Limits and abuse<br/>½ day"]
    p6 --> go{"Go / no-go<br/>30 developers"}
```

### Phase 0: machines and network (half a day)

Each Spark must hold its frequency under load, and each link between Sparks of the same model must give a stable throughput, without losses.

```bash
# Frequency, power, throttle reasons every 2 s (log on another machine)
nvidia-smi --query-gpu=timestamp,clocks.current.sm,power.draw,temperature.gpu,clocks_throttle_reasons.active --format=csv -l 2
# Real temperatures: ACPI zones read 8 to 15 °C higher than nvidia-smi on some units
watch -n 2 'cat /sys/class/thermal/thermal_zone*/temp'

# End-to-end jumbo frames (9000 MTU minus headers)
ping -M do -s 8972 <peer-roce-ip>

# RoCE throughput between each pair (perftest)
ib_write_bw -d <rdma-dev> --report_gbits              # on Spark A
ib_write_bw -d <rdma-dev> --report_gbits <spark-A-ip> # on Spark B

# NCCL collective bandwidth over 2 then 4 Sparks (nccl-tests)
mpirun -np 4 -H spark1,spark2,spark3,spark4 ./all_reduce_perf -b 8 -e 4G -f 2 -g 1

# Losses and pause frames before and after the trial
ethtool -S <roce-interface> | grep -Ei 'drop|discard|pause'
```

### Phase 1: capacity of each model alone (1 day per model)

Hit each vLLM server directly (without LiteLLM) and raise concurrency until the service objective breaks. The last step that holds is that model's **knee**.

```bash
for c in 1 2 4 8 16 24 32 48 64; do
  vllm bench serve --backend openai-chat --endpoint /v1/chat/completions \
    --base-url http://spark1:8000 --model deepseek-ai/DeepSeek-V4-Flash-0731 \
    --dataset-name random --random-input-len 16000 --random-output-len 800 \
    --num-prompts $((c*8)) --max-concurrency $c --num-warmups 4 \
    --percentile-metrics ttft,tpot,itl,e2el --metric-percentiles 50,95,99 \
    --goodput ttft:3000 tpot:50 \
    --save-result --result-dir results/ds-16k --label c$c
done
```

- Redo with `--random-input-len` at 4,000, 32,000 and 64,000: long prompts hit the KV wall much earlier.
- Redo with `--dataset-name prefix_repetition` (for example 30 prefixes of 12k tokens + 2k of suffix) to imitate 30 OpenCode sessions resending their history; compare TTFT with and without the prefix cache.
- `--goodput ttft:3000 tpot:50` only counts requests that meet TTFT < 3 s and 20 tok/s (TPOT is in ms per token). The knee is the point where goodput stops rising while the request rate keeps climbing.
- At each step, record `kv_cache_usage_perc`, `num_requests_waiting` and the preemptions on `/metrics`.
- Same sweep for `fast` (Qwen3.6-35B-A3B) and `vision` (Qwen3.8-27B).

### Phase 2: realistic mixed load, through LiteLLM (1 to 2 days)

Simulate the whole team at once, through the gateway, with growing agent contexts and think times: this is what OpenCode really sends.

1. Write a Locust (or k6) scenario: each virtual developer runs a session of 15 to 30 agent steps, with a context growing from ~10k to ~80k tokens and 5 to 30 s of thinking or tool time between steps.
2. Traffic mix: ~60% `code-agent`, ~30% `fast`, ~10% `vision`, plus the RAG tool's embedding and rerank calls.
3. Ramp up in steps: 10 → 20 → 30 → 45 virtual developers, 15 minutes per step, each with its own LiteLLM virtual key.
4. Record LiteLLM's `x-litellm-overhead-duration-ms` header, errors by status code, and each Spark's vLLM metrics.
5. Then a real pilot: 5 developers for a week, then 15, and replay their logged traffic (timestamps, prompt and output sizes per model) as the reference load for future updates.

### Phase 3: RAG under load (half a day)

Check that document ingestion does not slow the `vision` model that shares Spark 4, and that search stays fast while the phase 2 load runs.

```bash
# Embedding throughput
vllm bench serve --backend openai-embeddings --endpoint /v1/embeddings \
  --base-url http://spark4:8001 --model Qwen/Qwen3-Embedding-8B \
  --dataset-name random --random-input-len 512 --max-concurrency 32 --num-prompts 2000
# Rerank latency
vllm bench serve --backend vllm-rerank --endpoint /rerank \
  --base-url http://spark4:8002 --model Qwen/Qwen3-Reranker-4B \
  --dataset-name random-rerank --max-concurrency 8
```

- Measure the parser's speed in pages per minute on a mixed batch (native PDFs, scans, large register tables).
- Bulk-ingest ~2,000 pages of datasheets during phase 2; watch `vision`'s TPOT and Spark 4's `MemAvailable`.
- Run the recall@5 test of the RAG set (stage 4 and § 4.10 of [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md)), with and without reranker.

In our current stack, the embeddings (bge-m3) and the reranker run in `mcp-docs` on Spark 1, or on the annex server with PR #27: adapt the addresses and models.

### Phase 4: endurance and temperature (one night, then a hot day)

Run phase 2 at ~70% of the knee for 6 to 8 hours. The failures that appear here are thermal, memory leaks or a slow latency drift, invisible in short trials.

- Log frequency, power and ACPI temperatures every 10 s **on another machine**: an overheating Spark can cut its own power and lose its local logs.
- Success criteria: no frequency under 1,400 MHz under load, no shutdown, stable `MemAvailable`, p95 latency within 10% of the first hour's.
- Redo with the rack or room in its worst real condition (doors closed, summer temperature).

### Phase 5: failures and recovery (half a day)

Break one thing at a time and time how long developers are disrupted.

1. Kill vLLM on Spark 3: LiteLLM must send the `fast` traffic to its fallback; check `litellm_deployment_cooled_down` and the errors OpenCode sees.
2. Restart Spark 2: the TP=2 `code-agent` goes down entirely; check the fallback to `fast` and measure the time until "ready" (weights on local NVMe, not on NFS).
3. Unplug a 200 GbE link, then restart LiteLLM and its Postgres: no key lost, no request stuck.

### Phase 6: limits and abuse (half a day)

Check that malformed or greedy requests fail cleanly and never degrade other users.

- A prompt beyond `--max-model-len` returns a clean 400 error, and OpenCode compacts instead of crashing.
- A key that launches 20 agents in parallel gets 429s from LiteLLM (`max_parallel_requests`, `tpm_limit`, `rpm_limit` per key) while the others' TPOT stays within the objective.
- A request without `max_tokens` is capped by a server-side default value.
- Count malformed tool calls under heavy load: a wrong or missing `--tool-call-parser` shows up here first.

## Go / no-go before opening to the 30 developers

We only open to the whole team when every line passes at the 30 virtual developers level of phase 2.

| Check | Success | Phase |
|---|---|---|
| NCCL bandwidth stable over 3 trials, zero RoCE loss | Within 5% from one trial to another | 0 |
| `code-agent` knee | ≥ 15 simultaneous sessions at 32k context with p95 TPOT ≥ 20 tok/s | 1 |
| `fast` knee | ≥ 30 simultaneous requests with p95 TPOT ≥ 50 tok/s | 1 |
| p95 TTFT prefix cached (next turn) | < 3 s | 1 and 2 |
| Preemptions at 30 virtual developers | 0 | 2 |
| p95 LiteLLM overhead | < 50 ms | 2 |
| Error rate (all causes) | < 0.5% | 2 |
| Rerank p95 (50 candidates) / vector search p95 | < 500 ms / < 200 ms | 3 |
| RAG recall@5 with reranker | ≥ 85% on our 30 questions | 3 |
| 8 h endurance | No shutdown, frequency ≥ 1,400 MHz, latency drift < 10% | 4 |
| Recovery after a Spark restart | Fallback works; model back in under 10 min | 5 |
| Greedy key | Gets 429s; the others stay within the objective | 6 |

## What to tune when a limit is reached

Fix the cause the indicator points to. Adding Sparks or changing model comes last.

| Symptom | Probable cause | First settings |
|---|---|---|
| Preemptions, KV usage > 0.9 | KV reserve too small for the contexts | `--kv-cache-dtype fp8`; lower `--max-model-len`; raise `--gpu-memory-utilization` in small steps; per-key parallelism limit |
| Waiting requests, rising TTFT | Too many sequences, or long prefills blocking generation | Tune `--max-num-seqs` and `--max-num-batched-tokens`; keep chunked prefill; send short tasks to `fast` |
| High TTFT at every turn | The prefix cache is not helping | `--enable-prefix-caching`; check that OpenCode's system prompt is stable (no timestamp); always send a session to the same replica |
| TPOT dropping at high concurrency | Speculative decoding wasting compute | Fewer speculative tokens (2 instead of 4), or speculation turned off above a load threshold |
| Throughput dropping after 30 to 60 min | Thermal or power throttling | Airflow, room temperature; cap frequencies (`nvidia-smi -lgc`) to trade a bit of speed for stability |
| Processes killed for lack of memory, swap | Unified memory shared with the page cache and other processes | Lower `--gpu-memory-utilization`; do not host big jobs alongside; earlyoom; drop caches after loading the models |
| Slow TP model, NCCL warnings | Network configuration | 9000 MTU end to end, RoCE traffic class and PFC on the switch, `NCCL_SOCKET_IFNAME` and `UCX_NET_DEVICES` on the right interface |
| One user slows everyone down | No fairness at the gateway | Per key in LiteLLM: `max_parallel_requests`, `tpm_limit`, `rpm_limit`; per-team budgets |
| Malformed tool calls | Wrong parser or chat template | Suitable `--tool-call-parser` / `--reasoning-parser`; test with OpenCode before each update |

## Monitoring to set up

Prometheus and Grafana are to be installed **before phase 1**: each test reads the same dashboards that will be used in production. Prometheus already scrapes vLLM and the GPUs since issue #8; what follows completes it.

- **vLLM**: scrape `/metrics` on each server port (the same as the API); panels for running and waiting requests, KV usage, preemption rate, TTFT / ITL / end to end at p50-p95-p99, queue time, prefix cache hit rate and speculative decoding acceptance.
- **LiteLLM**: enable `callbacks: ["prometheus"]` in `litellm_settings`, scrape `/metrics` (set `PROMETHEUS_MULTIPROC_DIR` if there are several workers); track latency overhead, failed requests, holds, traffic per key and per team.
- **Machines**: node-exporter for `MemAvailable`, swap, disk and network counters; a small exporter for `nvidia-smi` frequency and power and the ACPI thermal zones, or a tool that knows the GB10 such as sparkview.
- **Network**: export the drop and pause counters of `ethtool -S` for each RoCE interface, and the switch port counters.
- **RAG**: latency histograms on the MCP search tool (`rechercher_docs`) and on the vector database (the RAG log of issue #9 already has the durations).
- **Alerts**: requests waiting for 5 min, any preemption, KV usage > 0.9 for 10 min, frequency < 1,400 MHz under load, ACPI zone > 90 °C, `MemAvailable` < 5 GB, LiteLLM error rate > 1%.

## Takeaways

- On long agent sessions, the KV cache limits first: we size in simultaneous sessions at 32k and 64k, not in tok/s.
- The phases follow in order (network, single model, whole team, RAG, endurance, failures, abuse) and end with a go / no-go grid.
- Each phase's result feeds the "capacity" criterion of the [final ranking](benchmark-modeles.md#final-ranking).

## Sources

- [vLLM metrics reference](https://docs.vllm.ai/en/v0.32.0/usage/metrics/)
- [vLLM metrics design (v1)](https://docs.vllm.ai/en/v0.12.0/design/metrics/)
- [vllm bench serve CLI](https://docs.vllm.ai/cli/bench/serve.html)
- [Grafana dashboard panels for vLLM: SigNoz](https://signoz.io/docs/dashboards/dashboard-templates/vllm-dashboard/)
- [LiteLLM Prometheus metrics](https://litellm.vercel.app/docs/proxy/prometheus)
- [LiteLLM benchmarks and overhead header](https://litellm.vercel.app/docs/benchmarks)
- [GB10 thermal shutdown, ACPI temperatures and nvidia-smi: AI Muninn](https://ai-muninn.com/en/blog/gx10-thermal-hard-poweroff)
- [DGX Spark power and temperature problems: AI Muninn](https://ai-muninn.com/en/blog/dgx-spark-30w-power-safety-mode)
- [sparkview, monitor that knows the GB10: GitHub](https://github.com/parallelArchitect/sparkview)
- [Unified memory and thermal operation of the Spark](https://claudeskills.info/skills/wshobson/agents/spark-memory-thermal-ops/)
- [DeepSeek-V4-Flash on 2 Sparks, KV reserve: GitHub elsung](https://github.com/elsung/dgx-spark-deepseek-v4-flash)
- [Qwen3.8-Flash-Next on 2 Sparks, KV reserve by memory fraction](https://huggingface.co/pocharlies/Qwen3.8-Flash-Next)
- [Qwen3.8-Flash-Next on 1 Spark: GitHub blazux](https://github.com/blazux/qwen3.8-Flash-DGX/wiki)
- [GLM-5.3-Flash in TP4 on 4 Sparks, KV and load time](https://huggingface.co/LibertAIDAI/GLM-5.3-Flash-NVFP4/discussions/5)
