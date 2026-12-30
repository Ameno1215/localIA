# Model benchmark and ranking process

> **Date**: 2026-11-17, updated 2026-12-11 · **Author**: Antonin · **Status**: in progress (stage 2 in progress on the duo, stages 3 and 4 to resume afterwards)

## Context

Eventually, the platform will run on **4 DGX Sparks linked together** (4 × 128 GB of unified memory), which will only run the models. We have to decide how to use them:

- **one large model split across the 4 Sparks**, as capable as possible, shared by everyone;
- or **a somewhat smaller model** (on 2 or 3 Sparks) **plus one or two small fast models** on the remaining Sparks, for simple questions, autocompletion or to absorb load.

To decide, we score each **model** and each **configuration** (split across Sparks, quantization, vLLM options) with the same process, in four stages. **The process is the same for 1, 2 or 4 Sparks and for any combination of models**: only the profiles change. The goal is not only the quality of answers, but also to **hold the load of many simultaneous users**.

Order matters. A configuration that produces errors, timeouts or truncated answers distorts all the scores measured afterwards. So we start by **finding the configuration that holds the load without errors**, then we check that it delivers **the announced performance**, and only then do we score it **on our own data**.

The technical detail of the measurements (sets, scoring, scripts) is in [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) for the public benchmarks and the in-house benchmark, and in the [README of the `bench/` suite](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md) ([PR #23](https://github.com/Ameno1215/localIA/pull/23)) for the load tests. This page explains the sequence and what each stage must produce.

## Overview

```mermaid
flowchart TD
    nouveau(["New model released,<br/>new vLLM image,<br/>new hardware"]) --> e1

    subgraph e1["Stage 1 · Inventory and first analysis"]
        e1a["List models and configurations<br/>that fit on 1, 2, 3 or 4 Sparks"]
        e1b["Collect published benchmarks<br/>(model cards, NVIDIA recipes, leaderboards)"]
        e1a --> e1b
    end

    subgraph e2["Stage 2 · Load tests (phases 0 to 7)"]
        e2a["python3 -m bench campagne<br/>network, capacity, mixed load, RAG,<br/>endurance, failures, limits"]
        e2b{"Go / no-go:<br/>zero errors, service<br/>objectives met?"}
        e2a --> e2b
    end

    subgraph e3["Stage 3 · Verification with public benchmarks"]
        e3a["scripts/bench-public.py<br/>on the chosen configuration"]
        e3b{"Measured figures<br/>≈ published figures?"}
        e3a --> e3b
    end

    subgraph e4["Stage 4 · In-house benchmark"]
        e4a["Our data: smart card,<br/>secure embedded, internal tickets,<br/>question answering, RAG on our standards"]
    end

    e1 -->|"shortlist<br/>5 to 8 models"| e2
    e2b -->|"no"| regl["Tune vLLM, LiteLLM, network<br/>(KV, MAX_SEQS, per-key limits)"]
    regl --> e2a
    e2b -->|"yes: settings frozen"| e3
    e3b -->|"no: profile badly tuned?"| corr["Fix the profile<br/>(parser, quantization,<br/>reasoning, max-tokens)"]
    corr --> e3a
    e3b -->|yes| e4
    e4 --> classement["Final ranking<br/>business quality × capacity"]
    classement --> adr["Written decision<br/>docs/decisions/"]
```

| Stage | Question | Cost | Output |
|---|---|---|---|
| 1. Inventory | What fits on our Sparks, and what do the published figures say? | Reading, a few hours | [Candidates table](candidats-modeles.md), shortlist |
| 2. Load | With which settings does the configuration run without errors, and how many users does it hold? | ~1 h (quick run) to ~15 h (full campaign) per configuration, plus tuning | Frozen settings, number of users held, go / no-go |
| 3. Public benchmarks | Do we find the published figures with these settings? | 1 to 3 h per model (quick), one night (full) | Validated model × configuration pairs, gaps explained |
| 4. In-house benchmark | Which one is best on our business? | Building the set: several engineer-days; running: one night per finalist | Score per use case, finalists separated |

Stages 2 and 3 ask nothing of the team beyond machine time. Stage 4 requires writing the cases: **we build the set starting now, in parallel with stages 2 and 3**, otherwise it will be the bottleneck. The same goes for the phase 3 RAG questions and the phase 7 tickets.

```mermaid
flowchart LR
    a["Stage 1<br/>15 to 25 models<br/>and variants"] --> b["Stage 2<br/>5 to 8 models,<br/>3 or 4 configurations"]
    b --> c["Stage 3<br/>configurations<br/>that hold the load"]
    c --> d["Stage 4<br/>2 or 3 finalists"]
    d --> e["1 configuration<br/>chosen"]
```

The numbers are orders of magnitude: what matters is that each stage shrinks the list before the next. The quick run of stage 2 (`campagne --rapide`, ~1 h) is enough to rule out a candidate that crashes or is far too slow, before spending a full campaign on it.

## Stage 1: list the models and configurations

### The hardware budget

| | Per Spark | 4 Sparks |
|---|---|---|
| Unified memory | 128 GB | 512 GB |
| Reservable by vLLM on the Spark that also carries the stack (Open WebUI, RAG, LiteLLM…) | ~86 to 92 GB (measured in duo, `VLLM_GPU_UTIL` 0.68 to 0.74) | |
| Reservable on a Spark that only runs vLLM | ~110 GB | |

When the stack moves to another machine (Luiza's PC, then the future hypervisor; see the annex server, [PR #27](https://github.com/Ameno1215/localIA/pull/27)), Spark 1 also gets back ~110 GB. Keep this in mind: it changes what fits on 4 Sparks.

A model must leave room for the **KV cache** (the context of ongoing users): a model that barely fits serves only one or two users at a time. Starting rule: weights ≤ 70% of the reserved memory.

### The configuration families

```mermaid
flowchart TB
    subgraph A["A · One large model on 4 Sparks"]
        direction LR
        a1["Spark 1<br/>L, 1/4"] === a2["Spark 2<br/>L, 1/4"] === a3["Spark 3<br/>L, 1/4"] === a4["Spark 4<br/>L, 1/4"]
    end

    subgraph B["B · A medium on 2 Sparks + one or two small"]
        direction LR
        b1["Spark 1<br/>M, 1/2"] === b2["Spark 2<br/>M, 1/2"]
        b2 ~~~ b3["Spark 3<br/>small S1"] ~~~ b4["Spark 4<br/>small S2<br/>or replica of S1"]
    end

    subgraph C["C · A medium-plus on 3 Sparks + a small"]
        direction LR
        c1["Spark 1<br/>M+, 1/3"] === c2["Spark 2<br/>M+, 1/3"] === c3["Spark 3<br/>M+, 1/3"]
        c3 ~~~ c4["Spark 4<br/>small S"]
    end

    subgraph D["D · Two duos"]
        direction LR
        d1["Spark 1<br/>M1, 1/2"] === d2["Spark 2<br/>M1, 1/2"]
        d2 ~~~ d3["Spark 3<br/>M2, 1/2"] === d4["Spark 4<br/>M2, 1/2"]
    end

    A ~~~ B ~~~ C ~~~ D
```

A double line links the Sparks that share one model. L: large model (300 to 400 GB of weights); M: medium model; S: small fast model; for D, M1 and M2 are two different models or two replicas of the same one.

| Family | Pros | Cons | To check |
|---|---|---|---|
| **A**: 1 large on 4 | Maximum quality, a single model to maintain | All users in the same queue; per-request throughput limited by the links between Sparks; if a Spark goes down, no model left | Cabling of the 4 Sparks (switch or mesh), TP=4 or TP=2 × PP=2 |
| **B**: medium on 2 + 1 or 2 small | Simple questions do not block long OpenCode sessions; a Spark failure = degraded service, not down | Requests must be routed (issues #17 and #18); the medium is less capable than the large | Routing quality, share of traffic the small one absorbs |
| **C**: medium on 3 + 1 small | More memory for a "medium-plus" model or for its KV cache | TP=3 is rarely possible (the number of heads must be divisible): goes through pipeline parallel, which is slower | Whether vLLM accepts the split across 3 |
| **D**: two duos | Full redundancy or two specialties (code / documentation) | Two medium models instead of one large | Whether two specialties are worth more than a larger generalist |

Each family then comes in **variants**: quantization (NVFP4, FP8), speculative decoding or not, reasoning enabled or not, maximum context. A variant = a `config/modeles-spark/*.env` profile.

### Collecting published benchmarks

For each candidate, a row in the [candidates table](candidats-modeles.md) with:

- total and active size, quantization, weights on disk, **minimum number of Sparks**;
- existence of a vLLM recipe for the DGX Spark (NVIDIA, recipes.vllm.ai, community) and required image;
- maximum context, tool calls (parser), reasoning, vision;
- license;
- published throughput (tok/s for 1 request on Spark, if any);
- **published benchmarks**, first those that stage 3 can redo: MMLU-Pro, GPQA Diamond, IFEval, HumanEval+ / MBPP+, Aider polyglot, RULER, LongBench v2. We also note those we do not redo but that matter to us (SWE-bench Verified, LiveCodeBench, TerminalBench), without putting them on the same level.

For each figure, we note **the source, date and conditions**: precision (BF16 or quantized), reasoning enabled or not, token budget, number of attempts. Without the conditions, a published figure is useless at stage 3. A figure provided only by the publisher and never reproduced is marked "unverified".

### Elimination criteria

A candidate leaves the list if it:

- fits no configuration with at least ~20% of memory for the KV cache;
- has no vLLM image that runs on ARM64 / GB10;
- does not call tools reliably (essential for OpenCode and the RAG through MCP);
- has a license incompatible with business use;
- is clearly below the others of its size on the published code and agent benchmarks.

**Deliverable**: the filled table, and a shortlist of 5 to 8 models for stage 2 (load), with at least one candidate per role (large, medium, small).

## Stage 2: find the configuration that holds the load without errors

Goal: know with which **settings** a configuration runs **without errors**, **how many simultaneous users** it holds, and whether it is ready to be opened to the whole team. This is where families A, B, C and D are really compared: a more capable model that only holds 3 users is not the right choice. The settings found here are **frozen** and used as is in stages 3 and 4.

The original plan is the **[load and limit test plan](plan-tests-charge.md)** (Tim, 2026-11-09). It is automated by the `bench/` suite ([PR #23](https://github.com/Ameno1215/localIA/pull/23), `bench-tests-charge` branch, not yet merged into `spark-duo`), which adds a phase 7. The full usage guide is in its [README](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md).

### What limits first

With around thirty OpenCode users, the first limit is almost never throughput in tokens per second. In order:

1. **The KV cache reserve**: simultaneous sessions ≈ KV reserve (tokens) ÷ average context per session. On the duo, the reserve is fixed at 12 GiB per Spark (~959k tokens): beyond that, vLLM queues requests or preempts them.
2. **Per-user speed** when they are many: total throughput goes up, but each receives fewer tokens per second.
3. **Temperature** on long runs (throttling, even a Spark shutdown).
4. **Fairness**: one developer's swarm of agents starving the others.

So we monitor per-layer indicators (KV usage, preemptions, waiting requests, TTFT, ITL, `MemAvailable`, frequency, RoCE losses, LiteLLM overhead…), not GPU utilization, which is close to 100% on a healthy server. The full table is in the [plan](plan-tests-charge.md#the-limits-layer-by-layer).

### Proposed service objectives

| Measure (p95) | Target |
|---|---|
| First token, next turn (prefix cached) | < 3 s |
| First token, cold 64k-token prompt | < 45 s |
| Generation speed per request | ≥ 20 tok/s on the agent model, ≥ 50 tok/s on the fast model |
| Inter-token latency p99 | < 150 ms |
| Error rate | < 0.5% |
| Queue wait | ≈ 0 most of the day |

Assumption: 10 to 15 active agent sessions on a normal day, more than 30 at peaks. These targets are to be adjusted after a week of real use; they answer decision 5 of PLAN-EVALUATION.

### The phases

```mermaid
flowchart LR
    p0["0 · Network<br/>NCCL, RoCE"] --> p1["1 · Capacity<br/>4K / 32K / 64K"]
    p1 --> p2["2 · Mixed load<br/>10 → 45 devs"]
    p2 --> p3["3 · RAG"]
    p3 --> p4["4 · Endurance<br/>8 h"]
    p4 --> p5["5 · Failures"]
    p5 --> p6["6 · Limits"]
    p6 --> go{"Go / no-go"}
    go -.-> p7["7 · Quality<br/>with OpenCode"]
```

| Phase | Command | Duration | What it does | What must pass |
|---|---|---|---|---|
| 0. Network | `./bench/reseau.sh` | ½ d | Stack stopped: `ib_write_bw` between each pair of Sparks, NCCL `all_reduce_perf` over 3 trials, RoCE loss counters, check that NCCL really goes over RDMA and not TCP | NCCL stable within 5% and above the profile's floor (10 GB/s; ~20 GB/s expected in duo), RDMA ≥ 80 Gb/s, zero loss |
| 1. Capacity | `python3 -m bench capacite` | 1 d / model | Each model alone, directly on vLLM, increasing number of clients, 4K, 32K and 64K-token prompts, in `froid` (cold: unique prompt, worst case) and `prefixe` (prefix: fixed history + 2K new tokens, like an OpenCode session) modes | The **knee**: the largest number of clients that holds zero errors, the role's minimum speed and the target TTFT |
| 2. Mixed load | `python3 -m bench charge --creer-cles` | 1–2 d | Virtual developers through LiteLLM, one key each, agent sessions of 10K to 80K tokens with think time, steps 10 → 20 → 30 → 45 | At 30 developers: zero preemptions, errors < 0.5%, TTFT and speed within the objective, LiteLLM overhead < 50 ms |
| 3. RAG | `python3 -m bench rag` (in the `mcp-docs` container) | ½ d | Latency of embeddings, of rerank over 50 candidates and of Qdrant; recall@5 with and without reranker | Rerank p95 < 500 ms, search p95 < 200 ms, recall@5 ≥ 85% |
| 4. Endurance | `python3 -m bench charge --endurance 8 --devs 21` + probes | 1 night | ~70% of the knee for 8 h, temperature and frequency probes launched from another machine | No shutdown, frequency ≥ 1,400 MHz, latency drift < 10% relative to the 1st hour |
| 5. Failures | `python3 -m bench pannes` | ½ d | Restarts vLLM, Spark 2's `ray-worker`, LiteLLM and Postgres; measures the disruption seen by clients | Working LiteLLM fallback (if there is a fallback model), recovery in under 10 min, no key lost |
| 6. Limits | `python3 -m bench limites` | ½ d | Prompt too long, key launching too many agents, request without `max_tokens`, malformed tool calls | Clean errors (400, 429), other users stay within the objective |
| 7. Quality | `python3 -m bench qualite [--vision]` | 2–3 d | OpenCode solves closed internal tickets on a copy of the repository; tests and checks (no `malloc`, cppcheck…) judge; questions on images | Outside go / no-go: it is the first building block of the in-house benchmark (stage 4) |

`python3 -m bench campagne` chains phases 0 to 6 unattended (~15 h, endurance included), then displays the [go / no-go](plan-tests-charge.md#go--no-go-before-opening-to-the-30-developers) grid. `--rapide` does a dry run of about 1 h, `--phases 1-3,6` only plays some of them. `python3 -m bench rapport` redoes the grid from the latest results. The phases are done in order: each eliminates a cause of error for the next (a latency problem in phase 2 can no longer come from a cable or an overheating Spark).

When a limit is reached, we first fix the cause the indicator points to (vLLM settings, LiteLLM per-key limits, network, cooling): the [settings table](plan-tests-charge.md#what-to-tune-when-a-limit-is-reached) gives the first ones to try. Adding Sparks or changing model comes last.

For multi-model configurations, automatic routing ([issue #18](https://github.com/Ameno1215/localIA/issues/18)) and the per-model load indicator ([issue #17](https://github.com/Ameno1215/localIA/issues/17)) are tested during phases 2 and 5.

### Measurement conditions

What the December campaigns on the duo taught us:

- **Clean machines**: restart the Sparks before a reference campaign, and check that no other client is running. A forgotten benchmark container (21 November to 9 December) and a full swap after 44 days without a restart divided network throughput by 7 and distorted all measurements of the period.
- **A verified vLLM startup**: speed at 1 client varies from one startup to another (~24 or ~30 tok/s). The reference protocol begins with a 3-min probe (1 client, 32K) and restarts vLLM up to twice if it is slow (p95 < 28 tok/s).
- **Long steps**: 10 min per step (1, 4, 8, 16 clients) instead of 3, which gave ±30% spread.
- **Two identical campaigns** before freezing a reference, to know the spread from one run to another.

The startup probe (`python3 -m bench demarrage`) and the reference protocol (`campagne --protocole reference`) currently only exist on Spark 1 (local branch `feat/bench-sonde-paliers-longs`), not yet on GitHub.

Known limit of phase 3: recall@5 is currently measured on **6 sample questions** about a fictitious standard in the repository. The 67% measured therefore says nothing about our real datasheets. About thirty real questions are needed, whose answer is on a known page of our standards: this set is in preparation. Phase 3 also runs alone, not during phase 2's load or during an ingestion, contrary to the plan.

### Where we stand (duo, Qwen3.8-Flash-Next NVFP4)

Detailed tracking is in [issue #33](https://github.com/Ameno1215/localIA/issues/33). Latest reference campaign on 10 December, after tuning (KV cache fixed at 12 GiB per Spark, 16 simultaneous requests): zero errors, but **no-go** (9 criteria met, 5 not met). At 32K cached: 0.8 s and 32 tok/s for 1 client, 2.5 s and 16 tok/s each for 8 clients. Fewer than 10 realistic developers meet the objective, total throughput caps around 47 tok/s from 20 developers, rerank p95 5.2 s. The limits are now per-client speed and KV cache size. Next steps: a second identical campaign to measure the spread, then the annex server ([PR #27](https://github.com/Ameno1215/localIA/pull/27)) with the same campaign.

### The result

- For each configuration: its **knee** per model (simultaneous sessions at 32K and 64K that meet the objective), its chosen settings, and the result of the go / no-go grid.
- The readable result remains one sentence: "**configuration X holds N active agent sessions while meeting the objective**".
- A configuration that fails go / no-go after tuning leaves the list, or is only kept for a reduced use (fewer users, small models for simple tasks).

**Deliverable**: a note in [docs/notes/](../notes/) per configuration (campaign report, frozen settings, go / no-go).

## Stage 3: check the published figures with the public benchmarks

Goal: make sure **our installation** (quantization, vLLM image, tool parser, reasoning, duo) really delivers the announced performance. A large gap almost always points to a badly tuned profile rather than a bad model. This stage does not yet rank the models on our business.

It is done **with the settings frozen at stage 2**, on machines where nothing else runs: otherwise timeouts and cut-off answers pass for bad scores.

The tool exists: `scripts/bench-public.py` (part 1, PR #16, detailed in § 2 of [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md)).

```bash
./scripts/bench-public.py preparer                                # once, with Internet
./scripts/modeles.py utiliser <profile>                           # load the candidate, stage 2 settings
./scripts/bench-public.py lancer --note "stage 3" --sans charge   # quick preset, 1 to 3 h
./scripts/bench-public.py lancer --preset complet --sans charge   # for the retained models, one night
./scripts/rapport-modeles.py                                      # comparison table
```

The `charge` (load) family of `bench-public.py` (a quick `vllm bench serve`) duplicates stage 2: we skip it (`--sans charge`).

### Comparing measured and published

For each measured benchmark that has a published equivalent:

| Benchmark | Published | Published conditions | Measured | Gap | Verdict |
|---|---|---|---|---|---|
| _e.g. MMLU-Pro_ | _~85.5_ | _estimate, reasoning_ | _85.6_ | _0_ | _validated_ |
| _e.g. GPQA Diamond_ | _91.5%_ | _NVFP4, reasoning, 131k tokens, NVIDIA recipe_ | _61_ | _−30_ | _diagnosis: answers cut off at 16,384 tokens_ |

Both examples come from the first full pass on the duo (Qwen3.8-Flash-Next NVFP4, 24 November).

```mermaid
flowchart TD
    m["Part 1 measurement"] --> q{"Gap with the published figure"}
    q -->|"≤ 3 points"| ok["Validated:<br/>the profile moves to stage 4"]
    q -->|"3 to 8 points"| cond{"Same conditions?<br/>(precision, reasoning,<br/>budget, harness)"}
    cond -->|no| ok2["Gap explained:<br/>noted, validated"]
    cond -->|yes| diag
    q -->|"> 8 points"| diag["Diagnosis"]
    diag --> d1["Truncated answers?<br/>(tronquees_pct, --max-tokens)"]
    diag --> d2["Tool or reasoning parser?"]
    diag --> d3["Chat template, quantization,<br/>fp8 KV cache?"]
    d1 & d2 & d3 --> fix["Fix the .env profile, rerun"]
    fix --> m
    diag -->|"gap persists<br/>after fixing"| out["Noted: the published figure<br/>is not reproducible here"]
```

The thresholds (3 and 8 points) are a starting point, to be adjusted once the real variability is known: `rapport-modeles.py` gives the standard deviation from two runs, and a gap smaller than that standard deviation is not a gap.

Not to forget:

- the public sets are in English, mostly Python, and some were seen during training: they detect a broken profile, they do not separate two good models;
- we also compare the **throughput** measured at stage 2 (tok/s for 1 client) with the NVIDIA recipes' throughput: a much lower throughput most often signals inactive speculative decoding or a different image;
- the output budget (`--max-tokens`, 16,384 by default) must match the published conditions: a model that reasons for a long time is cut off before its answer, which costs tens of points (GPQA, Aider);
- we test each model **with and without reasoning** (`--sans-raisonnement`): this is often where the choice between quality and latency is made.

**Deliverable**: a dated note in [docs/notes/](../notes/) per series of measurements (profiles, gaps, fixes made), and the list of validated model × configuration pairs.

## Stage 4: in-house benchmark on our field use cases

Goal: separate the finalists **on our business**, smart card and secure embedded, where no public benchmark says anything. This is the stage that decides. It corresponds to part 2 of [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) (§ 3 and 4), which gives the detailed rules.

Two pieces already exist in the load suite and are filled with the same material:

- **phase 7** (`python3 -m bench qualite`) has OpenCode solve tickets and judges them by the tests. It has only one example (`tampon-circulaire`): 15 to 20 closed tickets from our history are needed;
- **phase 3's recall@5** needs about thirty real questions on our standards, with the expected file and page. These questions also serve to score the RAG here.

### The two families of cases

**Resolution of known bugs** (§ 4.3 of PLAN-EVALUATION)

- **Real historical bugs**, taken from the ticket tracker and git: the symptom (ticket, trace, failing test) is given to the model, the fix commit is the reference, the regression tests judge. The most representative: buffer overflows, alignment, endianness, APDU state handling, fault-attack countermeasures.
- **Injected bugs** in a well-tested C module (mutation: `<` ↔ `<=`, ±1 offset, inverted condition, wrong index). Many cases with no human effort, scored by execution.
- We measure: % of bugs fixed, % of fixes that break another test, correct localization of the faulty function, size of the fix.

**Question answering** (§ 4.1 of PLAN-EVALUATION)

- Domain: ISO 7816-3/4, ISO 14443, GlobalPlatform, Java Card, EMV, Common Criteria, memory and energy constraints of a card, embedded code security.
- Three forms: multiple choice (scored automatically), short answer with expected facts (regex, `evals/normes.jsonl` format), open problem with a grid of expected points.
- 10% of questions without an answer or with a false premise: we expect a refusal or a correction, not an invention.
- Sources: questions actually asked in review or by a newcomer, errors already seen in models.

### Building the set

```mermaid
flowchart LR
    col["Collect<br/>tickets, commits,<br/>real questions"] --> fmt["Put in format<br/>(JSONL, origin field)"]
    fmt --> rel["Review<br/>by a 2nd engineer"]
    rel --> gel["Freeze a version<br/>(v1, v2…)"]
    gel --> run["Run the finalists<br/>(evaluer.py)"]
    run --> ana["Analyze failures"]
    ana -.->|"ambiguous or wrong case:<br/>fixed in the next version"| fmt
```

Rules that matter (detail in § 3 of PLAN-EVALUATION):

- **At least 50 cases per family**, ideally 100: below that, two close models cannot be told apart.
- Cases drawn from our code or documents are **confidential**: they live in `WS_DIR/evals-internes/` on the Spark, never in git. The repository only keeps the format and examples.
- A frozen version is no longer modified: we fix in the next version and rerun the finalists, otherwise the scores are no longer comparable.
- Scoring is done locally: by execution for bugs, by matching for multiple choice and expected facts, and by a local judge LLM **calibrated on 30 to 50 human ratings** only for open problems.

This set also unblocks [issue #12](https://github.com/Ameno1215/localIA/issues/12) (real reference questions for the fixed per-profile evaluation).

**Deliverable**: a score per family and per finalist, with a confidence interval, in `rapport-modeles.py`.

## Final ranking

Stage 1 is **eliminatory**: a candidate that fits no configuration goes no further. Stage 2 too, in part: a configuration that cannot run without errors leaves. Stage 3 serves as a **check**: a profile that does not reproduce the published figures is fixed before being scored. Stages 2 and 4 give the **score**.

Grid proposed as a starting point, to be decided:

| Criterion | Comes from | Proposed weight |
|---|---|---|
| Quality on our bugs | Stage 4 | 30% |
| Quality on our question answering | Stage 4 | 25% |
| Capacity: users held within the service objective | Stage 2 | 25% |
| Perceived speed: tok/s and first token at 1 user | Stage 2 | 10% |
| Operations: stability, official or community image, license, number of models to maintain | Stages 1 and 2 | 10% |

For multi-model configurations (B, C, D), quality is that of **the system**: requests go through routing, so the stage 4 score is measured through LiteLLM with the "auto" model, not model by model.

Between two finalists that are too close, we finish with a **blind human review**: Open WebUI's Arena mode (two anonymous answers side by side, team vote).

The final choice is written in [docs/decisions/](../decisions/), with the score table and the link to the measurement notes.

## When to redo the process

| Event | We resume at |
|---|---|
| New model released that fits our Sparks | Stage 1 (a row in the table), then stage 2 (quick run first) if it is promising |
| New vLLM image, new settings or new quantization of a retained model | Stage 2 (reference campaign), then stage 3 (quick preset) to check it has not regressed |
| Hardware or architecture change (services on Luiza's PC then the hypervisor, move to 4 Sparks with the switch) | Stage 1 for the configurations, then stages 2 and 3 |
| New version of the in-house set | Stage 4 for the current finalists |

The profile log (issue #7) and the per-profile report (issue #11) keep the history: each run is dated and tied to its installation, to follow the evolution over time.

## Takeaways

- Four stages: inventory, **load first** (find the settings that hold without errors), **public benchmarks next** (check that we get the announced performance with these settings), **in-house benchmark last** (score on our data).
- Same process for 1, 2 or 4 Sparks and for any combination of models, including small models for simple tasks.
- The load tests are automated (`python3 -m bench campagne`, phases 0 to 6, plus the phase 7 quality). On the duo, the configuration runs without errors but remains no-go: too slow beyond about ten developers.
- Stage 4 decides, and it is the longest to prepare: we write the bug cases, the question answering, the ~30 RAG questions on our standards and the phase 7 tickets starting now.
- To decide: the service objectives of the [load test plan](plan-tests-charge.md), who writes the cases and which internal material can be used (stage 4), the weights of the final grid, the cabling of the 4 Sparks.

## Links

- [Load and limit test plan](plan-tests-charge.md) (stage 2, Tim) and the `bench/` suite: [PR #23](https://github.com/Ameno1215/localIA/pull/23), [README](https://github.com/Ameno1215/localIA/blob/bench-tests-charge/bench/README.md), tracking of the duo campaigns in [issue #33](https://github.com/Ameno1215/localIA/issues/33)
- [PLAN-EVALUATION.md](../../PLAN-EVALUATION.md) and `scripts/bench-public.py`: [PR #16](https://github.com/Ameno1215/localIA/pull/16) (public benchmarks, stage 3, and in-house benchmark plan, stage 4)
- [Candidates table](candidats-modeles.md) (stage 1)
- Observability: [issue #6](https://github.com/Ameno1215/localIA/issues/6) and its sub-issues #7 (profile log), #8 (Prometheus, GPU), #9 (RAG log), #10, #11 (per-profile report), #12 (evaluation set)
- Load and routing: [issue #17](https://github.com/Ameno1215/localIA/issues/17) (per-model load indicator), [issue #18](https://github.com/Ameno1215/localIA/issues/18) ("auto" model by difficulty)
- Annex server: [PR #27](https://github.com/Ameno1215/localIA/pull/27)
- Current duo installation: [SPARK-DUO.md](../../SPARK-DUO.md), [overview](../architecture/vue-ensemble.md)
