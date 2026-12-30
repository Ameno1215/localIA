# Model evaluation plan by use case

Goal: know, **for each use of the team** (smart card OS, embedded C), which vLLM profile answers best, at what cost
(latency, memory, simultaneous users), and follow the evolution over time. Everything runs **locally**: code and
internal documents never leave the Spark, including for scoring (no judge in the cloud).

Two parts:

- **Part 1, public benchmarks** (§ 2, **implemented**: `scripts/bench-public.py`): recognized, automatic sets, with nothing
  to write. We launch, wait, compare the models and the installations. A quick first opinion, but a generic one.
- **Part 2, our use cases** (§ 3 to 6, to be built): smart card OS, standards, embedded C, requirements, our RAG. It is
  the one that decides, but it requires sets drawn from our code and our documents.

§ 7 lists the decisions to take, § 8 the order of implementation.

## 1. Starting point

What already exists on `spark-duo`:

| Element | What it does | Limit for comparison |
|---|---|---|
| `scripts/evaluer.py` | Sets `normes` (real RAG + expected facts as regex + cited source), `outils` (tool call or not), `code` (pytest in a container without network), `charge` (same prompt at 1/4/8 in parallel) | 6 + 4 + 4 sample cases: no difference between models is significant. Python code only. Temperature 0 imposed. |
| `scripts/rapport-modeles.py` | One row per profile: real LiteLLM traffic, Open WebUI thumbs, RAG log, Prometheus, latest evaluation | Only keeps **the latest** `.resume.json` of `evaluer.py` per profile: a second evaluation overwrites the first in the report. (The part 1 public benchmarks, on the other hand, are averaged.) |
| `scripts/bench-public.py` (this PR) | Part 1: public benchmarks, quick and full presets, results per profile and installation | Generic: says nothing about our domain. |
| `WS_DIR/logs/profils.jsonl` | Which profile was active when | — |
| `WS_DIR/logs/rag/rag-*.jsonl` | Each search: candidates, vector and rerank scores, kept ones, durations | The RAG configuration (index version, embedding model, reranker, chunk size, top-k) is not recorded in the evaluation results. |
| Prometheus | TTFT, latency, queue, generated tokens, GPU power | KV cache, preemptions and prefix cache not yet used in the report. |
| Issue #12 | `evals/normes.jsonl` only contains sample questions | Blocking for everything else: real reference questions are needed. |

Principle kept: **extend `evaluer.py` rather than adopt a big framework**, and only use external tools where
they bring something we would not do better ourselves (public benchmarks, load tests, RAG).

## 2. Part 1: public benchmarks (implemented)

Goal: a first opinion **without writing or exposing anything**, paying only for compute time. It compares profiles and
installations (single or duo, quantization, vLLM options, reasoning on or off, local or remote reranker) on
recognized public sets. It does not say which model knows our standards or our code best: that is part 2.

### 2.1 What runs

| Family | Benchmark | What it says | Scoring |
|---|---|---|---|
| connaissances (knowledge) | MMLU-Pro (engineering, computer science; everything in full), GPQA Diamond | General technical reasoning | Extracted letter, exact |
| consignes (instructions) | IFEval | Compliance with form instructions (length, format, required words) | Automatic checks |
| code | HumanEval+ and MBPP+ (EvalPlus), HumanEval C++ (MultiPL-E) | Writing a correct function | Tests executed, container without network |
| agent | Aider polyglot (C++ only in quick; C++, Python, Go, Rust, Java, JS in full) | Modifying files, fixing after tests fail | The exercise's tests, 2 attempts |
| contexte (context) | RULER (needles, variable tracking; 8k to 128k), LongBench v2 (full) | Does quality hold as the context grows | Exact / multiple choice |
| rag | BEIR: SciFact (quick), + NFCorpus, FiQA (full) | Do mcp-docs's embeddings and reranker bring up the right passages | nDCG@10, recall, MRR, before and after rerank |
| charge (load) | `vllm bench serve`: "chat" requests (1k → 500 tokens) and "agent" (32k → 800) | Latency and throughput by number of users | TTFT, time per token, goodput, KV cache, preemptions |

MultiPL-E has **no C variant**: the closest is C++. Embedded C is covered by part 2.

### 2.2 Presets

- **`rapide`** (quick, default): fixed subsets, always the same questions. Count about 1 h for a fast model
  and up to 3 h for a large model that reasons for a long time; `--sans agent` removes Aider, the longest family.
- **`complet`** (full): whole sets (MMLU-Pro limited to 100 questions per subject), RULER up to 128k, LongBench v2, three BEIR
  sets, load sweep from 1 to 32 users. One night.

The subsets are in `PRESETS` at the top of `scripts/bench-public.py`. Modifying them makes the old results
incomparable: the report only averages runs with the same preset.

### 2.3 Running

```bash
./scripts/bench-public.py preparer               # once, with Internet: Docker images and datasets
./scripts/bench-public.py lancer                 # active profile, quick preset
./scripts/bench-public.py lancer --preset complet --note "after moving to duo"
./scripts/bench-public.py lancer --sans-raisonnement --seulement connaissances,code   # same model, without thinking
./scripts/rapport-modeles.py                     # second table: public benchmarks
```

- The model is called **directly on vLLM** (127.0.0.1:8000): bench traffic does not distort the statistics of the
  real traffic that LiteLLM records. `--via-litellm` to also measure the gateway.
- Everything runs in containers (`services/bench-public/`, Aider image built from its repository at a pinned version).
  The code produced by the model for EvalPlus and MultiPL-E is executed in a container **without network**. Aider runs
  its tests in its own container, which needs the host's network to reach vLLM.
- After `preparer`, nothing more is downloaded, except for RULER: lm-eval fetches a list of public texts
  (Paul Graham essays) from GitHub at each generation.
- GPQA is conditional: accept on huggingface.co (`Idavidrein/gpqa`) and provide `HF_TOKEN` to `preparer`.
  Without it, the other sets are still prepared.
- Default output budget: 16,384 tokens per answer, reasoning included (`--max-tokens`). Cut-off answers are
  counted (`tronquees_pct`): a model that thinks too long is penalized, as in real use.

### 2.4 Results and comparison

Each run writes `WS_DIR/benchmarks/resultats/<date>_<profile>/` (raw answers, detail per family) and
`<date>_<profile>.resume.json` with:

- the **installation**: profile, single or duo, vLLM image, context, `gpu_util`, number of sequences, vLLM and
  speculative options, `.env.vllm`, reasoning, token budget, RAG configuration seen by mcp-docs (embeddings, reranker,
  local or annex server); its fingerprint (`config`) identifies the installation;
- the fingerprint of the preset's sets, the commit, the host, a free note;
- all the measurements, saved after each family (an interrupted run keeps what is done).

`rapport-modeles.py` shows one column per **profile × installation × preset**, with the average of all
runs and, as soon as there are two, their standard deviation. A gap between two models smaller than this standard deviation
is not a difference.

### 2.5 What this part does not say

- Public sets are in English, mostly in Python, and some may have been seen in the training of recent models
  (HumanEval, MMLU). They detect a broken, badly quantized or badly configured model (tool parser, reasoning),
  and rank roughly; they do not separate two good models on our business.
- Load is measured with synthetic requests of fixed size. The real mix (long OpenCode sessions plus
  short questions) is in part 2 (§ 5.1).
- Not hooked up for now: **SWE-bench Verified** (x86 Docker images, hours of compute: to consider on the
  annex server if it is x86), **LiveCodeBench** and **BigCodeBench** (harder, useful if HumanEval+ saturates above
  90%), **MTEB** (redundant with BEIR for our need, except French sets to add later).

## 3. Part 2: common rules for our sets

### 3.1 Data: public, synthetic, internal

Each case carries an `origine` (origin) field:

- `public`: drawn from an open benchmark, versioned in the repository (`evals/`) or downloaded once into `WS_DIR/benchmarks/`.
- `synthetique` (synthetic): made automatically from internal material (injected bug, injected inconsistency, removed comment).
  No human writing, but **stays confidential** since it contains internal code.
- `interne` (internal): written or validated by an engineer of the team, on real code or real specs.

Any `synthetique` or `interne` case lives in **`WS_DIR/evals-internes/`**, never in git. `evaluer.py` reads both
folders; the repository only keeps the examples and the format. Detailed results (which contain the answers) stay in
`WS_DIR/evals/`, already outside the repository.

Public benchmarks serve as a **safeguard** (the model is not broken, the tool parser works, quantization has not
degraded reasoning). They do not decide: on the uses that matter, only our `interne` and `synthetique` cases
represent our business (embedded C, ISO 7816, GlobalPlatform, Java Card, memory constraints).

### 3.2 Minimum size

With 6 questions, a model that gets 5 right and another 4 cannot be told apart. To separate two close models
you need **at least 50 cases per use**, ideally 100. The report will show a confidence interval (95% bootstrap)
and flag non-significant gaps.

### 3.3 Scoring methods, from most to least reliable

1. **Execution**: the code compiles, the tests pass, the coverage measured by gcov increases. No ambiguity.
2. **Exact or structured match**: requirement identifier, line number, multiple-choice option, APDU status, set of links.
   Precision, recall, F1.
3. **Expected facts** (regex or list of key points), like `normes.jsonl` today.
4. **LLM judge**, only when nothing objective exists (quality of an explanation, of a doc). With precautions (§ 3.4).
5. **Human review**: to calibrate the judge and to decide between the two finalists.

### 3.4 Using an LLM judge without being fooled

- Judge = the largest local model (today Nemotron 3.5 Super 120B), served **separately** from the evaluation: we first generate
  all the answers of all the profiles, then load the judge and score everything in one pass. Answers are stored,
  so we can rescore with another judge without rerunning everything.
- Explicit grid per case (list of expected points, disqualifying errors), not a global 1-to-10 score.
- **Blind pairwise** comparison (A against B, order reversed a second time) rather than an absolute score; a winner
  only counts if both orders agree.
- A model does not judge itself: when the candidate is the judge, we take the second largest from another family.
- **Calibration**: 30 to 50 judgments doubled by a human; we publish the agreement (Cohen's kappa). Below 0.6, the judge is
  not used for that use case.

### 3.5 What we record for each run

Additions to the `.resume.json` (and to each line of the `.jsonl`):

- `id_execution` (run id), the repository's git commit, fingerprint of the case sets (hash of the files), number of cases per origin;
- profile, mode (single / duo), vLLM image, context length, sampling parameters, reasoning on or off;
- RAG configuration: index version (already computed by `ingest.py`), embedding model, reranker and where it runs
  (Spark GPU or annex server CPU, PR #15), chunk size and overlap, number of candidates and top-k;
- for each answer: reasoning and answer tokens separately, `finish_reason` (a cut-off answer is a failure of its own kind).

`rapport-modeles.py` aggregates **all** runs of the same profile and the same configuration (mean, spread, number
of runs) instead of keeping the latest one.

### 3.6 Sampling

`evaluer.py` currently forces temperature 0 and seed 1. Reasoning models (Qwen3.x, Nemotron) are tuned for
their recommended parameters and often degrade in greedy mode (loops, cut-off answers). Proposal: each profile declares
its recommended parameters, the evaluation uses them, and each case is drawn **3 times** (average pass@1 and pass@3). Temperature 0
remains available as an option for quick regression tests. *To be decided (§ 7).*

### 3.7 Two run levels

- **Quick** (~15 min): launched automatically by `modeles.py utiliser`, as today. Fixed subset of each set
  (10 cases per use) + load at 1/4/8. Used to detect a regression.
- **Full** (one night): all cases, 3 draws, judge, load and context sweep. Launched by hand or by a systemd
  timer when the Spark is free, following `bench-public.py lancer --preset complet`. Used to compare.

## 4. Part 2: use cases

For each use: what we measure, the dataset, what can be reused, the scoring and the metrics.

### 4.1 Technical questions and engineering problems

**Measure**: accuracy on our domain (ISO 7816-3/4, ISO 14443, GlobalPlatform, Java Card, EMV, Common Criteria,
memory and energy constraints of a card), ability to reason about an engineering problem, to say "I don't know".

**Dataset**
- 50 to 100 `interne` questions written by the team, in three types: multiple choice (automatic scoring), short answer with expected
  facts (regex, current `normes.jsonl` format), open problem with a grid of expected points.
- Sources: questions actually asked in review, by a newcomer, on the team channel; known model errors.
- 10% of questions **without an answer in our documents** or with a false premise: we expect a refusal or a correction.
- The current `normes` set becomes a subset of it (questions that require the RAG).

**Part 1**: MMLU-Pro (engineering, computer science) and GPQA Diamond serve as a general reasoning safeguard; nothing
public covers our domain.

**Scoring**: multiple choice and expected facts automatic; open problems by the judge with a grid, calibrated by a human.

**Metrics**: % exact, % of facts covered, % of hallucinations (forbidden facts, invented references), % of correct refusals
on questions without an answer, tokens and duration per answer.

### 4.2 Writing code

**Measure**: producing correct embedded C, that compiles without warnings, respects our rules (MISRA, no dynamic
allocation, bounded sizes) and passes tests.

**Dataset**
- 30 to 50 `interne` tasks: a function to write with its signature, its contract (Doxygen comment) and hidden unit
  tests. Material: existing functions of our modules (we remove the body, keep the header and the tests), preferably the
  utilities with no hardware dependency (APDU/TLV parsing, BER-TLV, CRC, buffer handling, state machines).
- The current `code` set (Python, including `analyser_apdu`) stays as a public example.

**Part 1**: HumanEval+ / MBPP+ and MultiPL-E C++ (no C variant). Safeguards only: it is neither C nor
embedded. LiveCodeBench may be added if HumanEval+ saturates.

**Scoring**: execution. The current test container (`python:3.12-slim`, no network) is complemented by an `eval-c`
image built once, offline: `gcc`/`clang`, Unity or CppUTest (depending on what the team uses), `cppcheck`
with the MISRA addon, `gcovr`. If the team's cross compiler can run in a container, we add it to check
code size.

**Metrics**: pass@1 (and pass@3), % that compile with `-Wall -Wextra -Werror`, number of `cppcheck`/MISRA violations per
task, code and stack size (`-fstack-usage`) when measurable, tokens and duration.

### 4.3 Fixing bugs

**Measure**: from a symptom (failing test, trace, description), find and fix the defect without breaking the rest.

**Dataset**
- **Injected bugs** (`synthetique`), the main method because it gives many cases with no human effort: we take a C
  module with good tests, a mutation tool (Mull for C/C++, or a small in-house mutator: `<` ↔ `<=`, offset of
  ±1, inverted condition, removed `break`, wrong buffer index) creates variants; we keep those that make at least one
  test fail. The model receives the file, the test output and must return a fix.
- 20 to 30 **real historical bugs** (`interne`) taken from the ticket tracker and git: the fix commit gives
  the truth, the regression tests serve as judge. Rarer but more representative (overflows, alignment,
  endianness, security against fault attacks).

**Part 1**: Aider polyglot (fixing exercises after tests fail, C++ included). Later: SWE-bench
Multilingual (C and C++ repositories) and SWE-bench Verified, heavy (x86 Docker images, hours).

**Scoring**: execution (the test that failed passes, and so do all the others). Localization scored separately: does the fix
touch the right function?

**Metrics**: % fixed, % of fixes that break another test, % of correct localization, diff size
(a minimal fix is preferable), duration and tokens.

### 4.4 Explaining code

**Measure**: correctly explaining a function or a module (role, control flow, side effects, edge cases) without
inventing.

**Dataset**: 30 `interne` excerpts of varied size (a function, a file, a 2,000-line module) with, for
each, a **list of points the explanation must contain** and of classic errors, written by the code's author or a
reviewer. We can also ask **verifiable questions** about the code ("what does f return if the buffer is empty?", "which
status byte is returned if the file does not exist?"): exact answers, automatic scoring.

**Reusable**: little that is relevant (CodeXGLUE code-to-text is scored in BLEU, which does not measure correctness).

**Scoring**: verifiable questions exact; free explanations by the judge with the grid of points, calibrated.

**Metrics**: % of verifiable questions correct, % of points covered, number of false claims per explanation.

### 4.5 Documentation from code (code docs)

**Measure**: producing correct, complete Doxygen comments and module docs in the house format.

**Dataset** (`synthetique`): our functions that are already well documented. We remove the comment, the model rewrites it, we
compare with the original. Zero human cost to build the set.

**Scoring**
- Structure, automatic: Doxygen without warnings, each parameter documented, `@return`, `[in]/[out]` direction correct.
- Content: the judge compares the generated doc with the original (contradiction, omission of an edge case, invention).
- Optional "round trip" test: from the generated doc alone, another model answers the verifiable questions
  of § 4.4; a good doc makes it possible to answer them.

**Metrics**: % of docs without Doxygen warnings, % of correct parameters, judge score (contradictions, omissions),
% of correct answers in the round trip.

### 4.6 Extracting test requirements

**Measure**: from a spec (or a section of a standard), list the testable requirements, each atomic, with
condition and expected result.

**Dataset** (`interne`): 10 to 20 spec sections for which the team **already** has a validated requirements list
(from the requirements management tool, ReqIF export or spreadsheet). It is the reference truth; no new writing
if these lists exist.

**Reusable**: no public benchmark of this type in our domain.

**Scoring**: matching between extracted requirements and reference requirements. The judge only decides "same requirement or
not" for each candidate pair (pre-filtered by embedding similarity with bge-m3, already on the Spark), a simple question
where a judge is reliable, then automatic computation.

**Metrics**: recall (reference requirements found), precision (extracted requirements that really exist), %
of non-atomic or untestable requirements, duplicates.

### 4.7 Requirements coverage

**Measure**: from a list of requirements and a list of tests (names, descriptions, code), say which test covers
which requirement and which are not covered.

**Dataset** (`interne`): our existing traceability matrix on one or two modules. `synthetique` variant: we
remove a few tests from the list and check that the model flags the requirements that became orphaned.

**Scoring**: comparison of sets of (requirement, test) links, automatic.

**Metrics**: precision, recall and F1 on the links; recall on uncovered requirements (the most important: a missed
uncovered requirement is the costly error).

### 4.8 Code coverage by tests

Two distinct tasks, both scored by the actual execution of gcov, so without judgment:

1. **Analysis**: we give a C file and its tests; the model lists the uncovered functions and branches. Truth:
   real `gcovr` report. Metrics: precision and recall on uncovered branches.
2. **Test generation**: the model writes tests to cover what is missing. We compile and run them in `eval-c`.
   Metrics: % of tests that compile and pass, line/branch coverage gain, and **mutation score** of the
   new tests (do they kill the mutants of § 4.3?), which distinguishes a useful test from a test that executes without checking anything.

**Dataset** (`synthetique`): 10 to 20 C modules compilable on PC with their unit test framework.

### 4.9 Doc / code consistency

**Measure**: flag the gaps between a doc (spec, comment, module doc) and the code, without false alarms.

**Dataset**
- Base: doc/code pairs judged consistent by the team.
- `synthetique`: we inject an inconsistency either in the doc (value, order of steps, changed error code) or in the code
  (mutations of § 4.3 on documented lines). The position of the gap is known.
- Half of the pairs left intact: a model that always cries wolf must be penalized.
- A few real gaps found in review (`interne`).

**Scoring**: automatic (gap flagged or not, at the right line or section).

**Metrics**: recall on injected gaps, false alarm rate on intact pairs, localization precision.

### 4.10 RAG: search and answers

We evaluate **search** (without LLM, fast, lets us test many configurations) and the **answer**
(with the LLM, costly) separately.

**Dataset**
- 100 questions with known relevant passages (`qrels`: question → documents and pages). Construction: the model proposes
  questions from randomly drawn chunks, a human keeps the good ones and adjusts; + all the questions of § 4.1 that
  depend on the docs. Generated questions are too close to the text: at least a third of the questions must be written by
  humans, rephrased the way they are really asked.
- Questions without an answer in the base (abstention expected).
- The real RAG log (`logs/rag/`) gives the distribution of real questions: we use it to choose the themes, without
  copying colleagues' questions into the set without their agreement.

**Part 1**: the `rag` family already measures our embeddings and our reranker on public BEIR sets
(`services/bench-public/rag_beir.py`). Part 2 reuses the same code with our qrels instead of the public sets. RAGAS
(faithfulness, context precision and recall) can score the answers through a local judge, to be calibrated as in § 3.4.

**What we vary (search only)**: embedding model, reranker or not, number of candidates (20 today), top-k
(5), chunk size and overlap (1,200 / 200 characters), hybrid BM25 + vector search, reranker on GPU or CPU
(PR #15). Each variant = an index version, recorded in the results.

**Scoring**: search automatic with the qrels; answer with the expected facts and the cited source (already in
`eval_normes`), plus the judge for faithfulness (the answer says nothing that the passages do not say).

**Metrics**: recall@5 and @20, MRR, nDCG@5, search latency (embed, Qdrant, rerank: already in the RAG log);
for the answer: % correct, % with the right source cited, invented references, faithfulness, % of correct abstention, number
of tool calls per question.

## 5. Part 2: system behavior in real use

These measurements do not depend on the use cases but on the stack (model, quantization, single/duo, maximum context, KV
cache). They are read together with quality: a better model that only holds 3 users is not the right choice.

### 5.1 Simultaneous users

**Tools**: part 1 (`charge` family) already launches `vllm bench serve` with two fixed sizes. Here we complete it with
sizes drawn from real traffic, launched against LiteLLM to measure the whole stack and against vLLM to isolate the model.

**Scenarios**
- Arrival rate sweep (requests/s) up to saturation, and fixed concurrency 1, 4, 8, 16, 32.
- **Realistic request profiles**, drawn from the real sizes in the LiteLLM rows (input and output tokens, never the
  text): an OpenCode session sends 30 to 60k tokens of context, an Open WebUI question a few hundred. The mix
  of the two is the critical case.
- Shared prefix (same system prompt + same repository) to measure the prefix cache gain.

**Metrics**: TTFT p50/p95, inter-token latency p50/p95, total throughput, and above all **goodput**: number of requests per
second that meet a service objective (for example TTFT < 3 s and > 15 tokens/s per user). The readable result
is "this profile holds N active users with this objective". *The objective is to be set (§ 7).*

### 5.2 Long contexts

**Measure**: does quality hold as the context grows, and how much does prefill cost?

**Tools**: RULER and LongBench v2 in part 1 (up to 128k; to push to the profile's maximum, 262,144, if useful).
Here an in-house version: verifiable questions
of § 4.4 asked with **a whole module of our code** in the context, at growing sizes, with the answer at
different depths.

**Metrics**: accuracy by length and by depth, length at which accuracy falls below 80% of that at 8k,
TTFT as a function of length (prefill cost), KV memory consumed.

### 5.3 Long reasoning

**Measure**: what reasoning brings, what it costs, and when it derails.

**Set**: the engineering problems (§ 4.1) and the bugs (§ 4.3), with reasoning on, off, and at several budgets
when the model allows it.

**Metrics**: accuracy gain compared with non-reasoning mode, reasoning tokens (median, p95, max), % of
cut-off answers (`finish_reason = length`), % of loops (repetition detected), end-to-end duration. For interactive
use, the readable result is "accuracy obtained in under 60 s".

### 5.4 KV cache pressure

**Measure**: what happens when several long sessions saturate the KV memory (preemption, recomputation, queues).

**Scenario**: N simulated OpenCode sessions at 32–64k of context each, increased until saturation, in single and
duo (TP2 gives more KV per sequence: to check on our profiles).

**Prometheus metrics** (already collected, to add to the report): `vllm:kv_cache_usage_perc`, `vllm:num_requests_running` and
`vllm:num_requests_waiting`, `vllm:num_preemptions_total`, prefix cache hit rate. Readable result: number of
simultaneous long sessions before the first preemption, and TTFT degradation beyond.

## 6. Part 2: extending the scripts

Without writing the harness here, the proposed shape:

- **`scripts/evaluer.py`** remains the orchestrator. Additions: `--niveau rapide|complet` (level), `--tirages N` (draws), reading
  of `WS_DIR/evals-internes/`, metadata of § 3.5, separation of generation / scoring (answers are stored, scoring
  can be rerun), one set per use: `questions`, `code_c`, `bugs`, `explication`, `doc`, `exigences`, `tracabilite`,
  `couverture`, `coherence`, `rag_reponse`. The current sets `normes`, `outils`, `code` are kept.
- **`scripts/juger.py`**: loads the answers of one or more runs, calls the judge (the judge profile must be active),
  writes the scores next to them. Handles pairwise comparisons and the export of the human calibration sample.
- **`scripts/eval-rag.py`**: search only, without LLM, on our qrels and one or more index versions; reuses the
  metrics of `services/bench-public/rag_beir.py` (recall@k, MRR, nDCG).
- **Realistic load**: new scenarios in `SCENARIOS` of `bench-public.py` (sizes drawn from the LiteLLM rows,
  simultaneous long sessions for KV pressure, § 5).
- **`scripts/fabriquer-cas.py`**: generates the `synthetique` cases (mutants, removed comments, injected inconsistencies) from
  an internal code repository mounted read-only.
- **`eval-c` image**: gcc/clang, the team's unit test framework, cppcheck + MISRA, gcovr, Mull. Built once
  with network access then used without network, like `executer_tests` today.
- **`scripts/rapport-modeles.py`**: aggregates all runs (mean, confidence interval, number of runs),
  one column per use, and a "quality × capacity" view (score per use against the number of users held).

The part 1 results format (installation, fingerprint, all runs kept and averaged) serves as a model for
`evaluer.py`.

Human review: Open WebUI has an **Arena** mode (two anonymous models side by side, vote, Elo ranking). In duo mode we can
serve two profiles at once; otherwise we compare the stored answers in a simple voting page. It is the final judge
between two finalists, and the source of judge calibration.

## 7. Decisions to take

1. **Who writes the reference questions and answers**, and how much time is spent on it. Estimate: 2 engineers × 1 day for
   100 technical and RAG questions (with answers and sources), half a day for 30 explanation grids. Without it, only
   the `synthetique` and public sets are available.
2. **Which internal material can be used**: one or two C modules compilable on PC with good tests, specs with
   their validated requirements, a traceability matrix, the bug history. And which unit test framework the team
   uses (Unity/Ceedling, CppUTest, GoogleTest, other), and whether Java Card is also in scope.
3. **Judge**: accept a local LLM judge (the largest profile) for uses without objective truth, provided it is
   calibrated on 30 to 50 human judgments.
4. **Sampling**: move to the parameters recommended per model with 3 draws (proposed), or keep temperature 0.
5. **Service objective** for load: how many simultaneous users to target and which latencies are acceptable
   (for example TTFT < 3 s for Open WebUI, < 10 s for an OpenCode request at 50k of context).
6. **Slot** for the full evaluation: one night per profile occupies the Spark; to be fitted around real use. The quick part 1
   takes 1 to 3 h: to launch outside usage hours, it loads the GPU like several users.
7. **GPQA**: accept its conditions on Hugging Face (team account) to include it, otherwise remove it from the presets.

## 8. Staged rollout

**Now: part 1**
- `./scripts/bench-public.py preparer` then `lancer` on each candidate profile, quick first. First ranking, and
  check that no profile is broken (tools, reasoning, context).
- Compare single and duo, reasoning on or off, local or remote reranker (PR #15): what part 1 measures
  best.

**Phase 0: hygiene of part 2 results** (1 to 2 days, prerequisite for the rest)
- Metadata of § 3.5 (including the RAG configuration), no more runs overwritten in the report, `WS_DIR/evals-internes/`
  folder, `--tirages`, reasoning tokens and `finish_reason` recorded.
- KV and preemption metrics added to the report.

**Phase 1: what is useful right away** (1 week)
- First 50 real technical questions (unblocks issue #12) and the qrels of 50 RAG questions.
- `eval-rag.py`: search only, comparison of 3 or 4 index configurations. No need to change model, so
  quick to iterate and useful even before choosing the LLM.
- Realistic load scenarios and service objective: answers "how many users" on our traffic.

**Phase 2: C code, objective and automatic** (1 to 2 weeks)
- `eval-c` image, code writing (functions removed from our modules), bugs injected by mutation, gcov coverage
  (analysis and test generation). Everything is scored by execution: no dependency on the judge.

**Phase 3: documentation, requirements, consistency** (2 weeks)
- `juger.py` and human calibration of the judge.
- Code docs (round trip with the existing comments), explanation, requirements extraction, traceability, doc/code
  consistency with injected inconsistencies.

**Phase 4: long context, reasoning, agent** (as time allows)
- Long context on our code, reasoning budgets, KV pressure in duo.
- Evaluation in agent mode (non-interactive OpenCode on bug and code tasks), then SWE-bench Multilingual.
- Open WebUI Arena between the two finalists.

At the end of phase 2, the report already gives an answer per use for code, RAG and capacity, which covers
the essentials of the model choice.
