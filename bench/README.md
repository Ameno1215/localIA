# Load and limit test suite

This suite automates the test plan of the "LLM Benchmark — 4× DGX Spark cluster" document, phases 0 to 7, up to the go / no-go table. It runs on the test PC (`pc-test` profile) as well as on the DGX Spark duo described in [SPARK-DUO.md](../SPARK-DUO.md) (`spark` profile).

It only uses the Python 3.11+ standard library: nothing to install, it runs offline. Commands are run **from the repository root**.

> Command names (`calibrer`, `campagne`, `capacite`, `charge`, `rag`, `pannes`, `limites`, `qualite`, `demarrage`, `rapport`, `journaux`, `thermique`), their options and the `config.toml` keys are in French in the code and are quoted as they are, with a translation on first use.

```bash
python3 -m bench --help
```

## Before you start

1. **Choose the profile** in [config.toml](config.toml). `pc-test` is the default profile, except on the machines listed in `[profils_par_hote]`: Spark 1 (`spark-4c7c`) automatically takes the `spark` profile. `--profil` or `BENCH_PROFIL` always take precedence. The go / no-go report only reads the results of the requested profile. For the duo, export `BENCH_PROFIL=spark` (or pass `--profil spark`) if you run elsewhere than on Spark 1, and run phases 1 to 6 **on Spark 1, from the duo folder** (`/home/admin_spark4c7c/data/ws/ia-locale-duo`):
   - LiteLLM only listens there on `127.0.0.1:4000`;
   - vLLM is only open to the cable and to Docker, and requires `VLLM_API_KEY`, which the suite reads from `.env` (the role's `cle_env`);
   - the duo serves a single model, `qwen-local`: only the `code-agent` role exists, and the report has no "Genou de fast" (fast knee) line.
   
   With `VLLM_MAX_SEQS=8` (current model profiles), vLLM only processes 8 requests at a time: the phase 1 knee caps at 8, below the target of 15. Raise `VLLM_MAX_SEQS` in the model profile to find out what the duo really holds.
2. **The key** is read from `BENCH_CLE`, otherwise from `LITELLM_MASTER_KEY` (environment, then `.env`).
3. **Set up Prometheus and Grafana** before phase 1, as the plan requires. The suite itself reads `/metrics` on each vLLM listed in `metriques`, which gives KV cache usage, preemptions and the prefix cache hit rate.
4. **Calibrate the prompt generator**, once per model, so that the target lengths (4K, 32K, 64K tokens) are accurate:
   ```bash
   python3 -m bench calibrer
   ```

## Run everything at once

On Spark 1, in `tmux` (the campaign lasts about 15 h, including the 8 h endurance):

```bash
python3 -m bench campagne
```

The command chains phases 0 to 6, then displays the go / no-go table. Each phase runs in its own process, with its logs. A failed phase does not stop the following ones; the final summary says which succeeded, failed or were skipped, and it is saved in `resultats/campagne-*.json`.

**Start with a dry run** of the whole chain, with reduced steps and durations (about 1 h):

```bash
python3 -m bench campagne --rapide
```

Useful options:
- `--phases 1-3,6`: only play some of the phases;
- `--endurance-heures 0`: skip phase 4;
- `--pannes-manuelles`: also play the failures without a `commande` (cable unplugged, Spark 2 restarted), which requires being at the terminal;
- `--arreter-sur-echec`: stop at the first failed phase;
- `--duo-allume`: phase 0 without stopping vLLM (no 11-minute restart, but less clean measurements).

By default, the campaign runs unattended: phase 5 only plays the failures that have a `commande`. Phase 1 first calibrates if not already done. The settings are in `[profils.<name>.campagne]` of [config.toml](config.toml):
- network variables for phase 0;
- Docker command of phase 3;
- endurance duration, number of virtual developers and thermal probes of each node for phase 4;
- failures of the quick run.

### Reference protocol: comparing two architectures

To compare the current duo and the setup with an annex server, each campaign must start from the same state and produce stable figures. The normal campaign does not guarantee this, for two reasons observed on 10/12/2026 on the duo:

1. **vLLM's startup has two modes.** With exactly the same config, a single client generates at about 30 tok/s after some startups, at about 24 tok/s after others (out of 6 startups: 2 fast, 4 slow). The cause has not been found: neither memory at startup, nor GPU frequencies (2.4 GHz, no throttling), nor NCCL (two halves of the cable, same channels), nor CPU cores (pinning to the X925 tried, no effect). The mode is fixed at startup and does not change afterwards.
2. **3-minute steps are too short under load.** At 8 or 16 clients with 32K or 64K prompts, only 4 to 24 requests complete per step. The p95 then depends on one or two requests and their arrival order: the same config measured twice gave 40 or 61 tok/s of total throughput at 32K × 8 clients, i.e. ±30% or more.

The `reference` protocol fixes both:

```bash
python3 -m bench campagne --protocole reference --phases 0-3,6
```

- **Startup probe** before phase 1 (`python3 -m bench demarrage`, also usable on its own): 3 min with 1 client, 32K prompt in `prefixe` mode, the 1st request being discarded. The speed kept is the p95 (the slowest request): in fast mode, all requests run at ~30 tok/s; in slow mode, only some slow down, so that the median can stay at 27-30 tok/s while the p95 drops to 22-26. Below 28 tok/s at p95, vLLM is restarted (Spark 2's ray-worker then Spark 1's vLLM, `--force-recreate`, ~10 min) and the probe redone, at most 2 times. If it is still slow, the campaign continues, but the summary shows ⚠ and `campagne-*.json` notes it (`sonde_demarrage`): these results are not comparable with those of a fast startup. 32K rather than 4K, because at 4K the two modes separate less clearly.
- **Tightened phase 1, long steps**: 10 min per step instead of 3; in `prefixe` mode, 1, 4, 8 and 16 clients (instead of 1, 2, 4, 6, 8, 12, 16) at 4K, 32K and 64K; in `froid` mode, only 1 client at the three lengths, to keep the TTFT of reading a large new prompt. About 3 times more requests per step; in exchange, the knee is located less finely ("between 4 and 8" rather than "at 6").
- **The rest does not change**: phase 2 (already 15-min steps), phases 0, 3 and 6, vLLM settings.

Duration on the duo: phase 0 ≈ 25 min (vLLM restart included), probe 3 to 30 min depending on restarts, phase 1 ≈ 2 h 30, phase 2 ≈ 1 h, phase 3 ≈ 5 min, phase 6 ≈ 15 min, i.e. **about 4 h 30 to 5 h**. To measure the gap between two campaigns, play it twice (two nights, or a night and a day).

The protocol is described in `[profils.spark.campagne.protocoles.reference]` (options added to each phase), the probe in `[profils.spark.demarrage]` and vLLM's restart in `relance_vllm`. Another protocol is added the same way. Phase 1 also accepts `--niveaux-froid` on its own, for example `python3 -m bench capacite --niveaux 1,4,8,16 --niveaux-froid 1 --duree 600`.

## The phases

| Phase | Command | Duration (Spark) | What is measured |
|---|---|---|---|
| 0 Network | `./bench/reseau.sh` (see below) | ½ d | `ib_write_bw` per pair, NCCL `all_reduce_perf` over 3 trials, RoCE losses, node survey |
| 1 Capacity | `python3 -m bench capacite` | 1 d / model | Knee of each model directly on vLLM, `froid` (cold) and `prefixe` (prefix) modes, at 4K / 32K / 64K |
| 2 Mixed load | `python3 -m bench charge --creer-cles` | 1–2 d | 10 → 20 → 30 → 45 virtual developers through LiteLLM, context from 10K to 80K, think time |
| 3 RAG | `python3 -m bench rag` (see below) | ½ d | p95 latency of embeddings, of rerank over 50 candidates and of Qdrant; recall@5 with and without reranker |
| 4 Endurance | `python3 -m bench charge --endurance 8 --devs 21` + probes | 1 night | Latency drift relative to the 1st hour; frequency, ACPI, memory, shutdowns |
| 5 Failures | `python3 -m bench pannes` | ½ d | Impact duration as seen by clients, errors, fallback model |
| 6 Limits | `python3 -m bench limites` | ½ d | Prompt too long, greedy key (429), missing `max_tokens`, malformed tool calls |
| 7 Quality | `python3 -m bench qualite [--vision]` | 2–3 d | Internal tickets solved by OpenCode, C checks, vision questions |
| 0 to 6 | `python3 -m bench campagne` | ≈ 15 h | All phases in a row, then the report (see above) |
| — | `python3 -m bench demarrage` | 3 min | Startup probe: is vLLM in fast or slow mode? (see above) |
| — | `python3 -m bench rapport` | — | Go / no-go table from the latest result of each phase |
| — | `python3 -m bench journaux` | — | Copy of the last hour's logs (see below) |

Results (JSON) and reports (Markdown) go to `bench/resultats/`, which is not versioned. Each command accepts `--help`. Durations and steps come from the config and can be overridden on the command line, for example `--niveaux 1,4,16 --duree 60`.

### Phase 0: the duo's cable

From Spark 1, with each Spark's account and cable IP:

```bash
NOEUDS="admin_spark4c7c@192.168.100.10 admin_spark19e5@192.168.100.11" IB_DEV=rocep1s0f0 IFACE=enp1s0f0np0 NCCL_HCA=rocep1s0f0,roceP2p1s0f0 ./bench/reseau.sh
```

The script drives both Sparks over ssh, **including Spark 1 itself**, and never asks for a password. At the start, it checks key-based access to each node; if it is missing, it stops and prints the commands to run once. On the duo, from Spark 1:

```bash
ssh-copy-id admin_spark4c7c@192.168.100.10
```

```bash
ssh-copy-id admin_spark19e5@192.168.100.11
```

(preceded by `ssh-keygen -t ed25519` if there is no key yet). The same key is used for the logs, the thermal probes and the `spark2-ray-worker` failure.

What the phase checks, each point giving ✅ or ❌:
- **`nccl_stable`**: spread of less than 5% between the 3 NCCL trials;
- **`nccl_debit`**: each NCCL trial exceeds `NCCL_MIN_GO_S`, measured on **large messages** (the largest size of the sweep). The `Avg bus bandwidth` line of `all_reduce_perf` is not used: it averages all sizes, small ones included, and underestimates the link by a factor of 10. The latency of 8-byte messages is also recorded: this is what vLLM pays at each layer, for each token. Below the threshold, NCCL has probably fallen back to TCP (`NET/Socket`), stable but slow;
- **`ib_debit`**: `ib_write_bw` exceeds `IB_MIN_GBITS`. 90 to 100 Gb/s is expected for one half of the port (SPARK-DUO.md, section 3.4);
- **`zero_perte`** (zero loss): no `drop` or `discard` counter increases. `pause` frames (RoCE flow control, normal under load) are recorded separately, without failing the phase.

The thresholds are 0 (no threshold) when the script is run by hand without setting them. In a campaign, they come from the profile: 80 Gb/s and 10 GB/s on the duo. The NCCL floor is an estimate, to be adjusted after the first measurement.

The measurement must be done **with the stack stopped**: vLLM takes 68% of the GPU memory and uses the same cable. The campaign stops vLLM and Spark 2's `ray-worker`, measures, restarts them (Spark 2 first), then waits for vLLM to answer before phase 1, about 11 minutes. It restarts even if phase 0 fails or if you press Ctrl+C. `--duo-allume` measures without stopping anything.

Each NCCL or `ib_write_bw` trial is limited to `DELAI_ESSAI_S` (300 s by default): beyond that, it is killed, marked as failed, and the phase continues. At the end of the phase, even after Ctrl+C, the tests still alive on the nodes are stopped. `mpirun` is only used to launch the processes: it is confined to the cable interface, which prevents Open MPI from trying to go through the Docker networks or the team network (blocked by the firewall), a classic cause of hangs. Each trial's log (`NCCL_DEBUG=INFO`) says whether NCCL goes over RDMA (`NET/IB`) or TCP (`NET/Socket`), which the **`nccl_rdma`** check verifies.

Before touching the stack, the campaign checks ssh access and the tools on each Spark (`bench/reseau.sh --verifier`). If any are missing, it stops saying which ones and leaves vLLM running. If an NCCL trial fails, `mpirun`'s output is displayed and kept in `bench/resultats/reseau-nccl-*.log`.

**Install the tools, on each of the two Sparks** (Open MPI, `ib_write_bw`, `ethtool`):

```bash
sudo apt install perftest ethtool openmpi-bin libopenmpi-dev
```

**Then build `nccl-tests`, at the same path on both Sparks** (`mpirun` launches `all_reduce_perf` at the same place on each node):

```bash
sudo git clone https://github.com/NVIDIA/nccl-tests.git /opt/nccl-tests && sudo chown -R "$USER": /opt/nccl-tests
```

```bash
make -C /opt/nccl-tests -j MPI=1 MPI_HOME=/usr/lib/aarch64-linux-gnu/openmpi CUDA_HOME=/usr/local/cuda NVCC_GENCODE="-gencode=arch=compute_121,code=sm_121"
```

`sm_121` is the GB10's architecture. If the build does not find `nccl.h`, NCCL is not installed on the system (vLLM has its own, inside its container). Two solutions:
- the package from NVIDIA's CUDA repository, if offered (`apt-cache policy libnccl-dev`): `sudo apt install libnccl2 libnccl-dev`;
- otherwise, build NCCL in `/opt/nccl`, then add `NCCL_HOME=/opt/nccl/build` to nccl-tests' `make` command:

```bash
sudo git clone https://github.com/NVIDIA/nccl.git /opt/nccl && sudo chown -R "$USER": /opt/nccl
```

```bash
make -C /opt/nccl -j src.build CUDA_HOME=/usr/local/cuda NVCC_GENCODE="-gencode=arch=compute_121,code=sm_121"
```

`reseau.sh` automatically adds `/opt/nccl/build/lib` to `LD_LIBRARY_PATH` if it exists, and passes it to `mpirun` (another folder: `NCCL_HOME`). For a path other than `/opt/nccl-tests/build`, add `NCCL_TESTS = "…"` in `[profils.spark.campagne.reseau]`.

Check without stopping anything:

```bash
python3 -m bench campagne --phases 0 --duo-allume
```

Or only the tools:

```bash
NOEUDS="admin_spark4c7c@192.168.100.10 admin_spark19e5@192.168.100.11" IB_DEV=rocep1s0f0 IFACE=enp1s0f0np0 ./bench/reseau.sh --verifier
```

### Phase 1: what each mode is for

- **`froid`** (cold): each request sends a unique prompt. This is the worst case, that of the first turn on a large repository.
- **`prefixe`** (prefix): each client keeps a fixed history and only adds a 2K-token suffix, like an OpenCode session.

To compare with and without the prefix cache, restart vLLM without `--enable-prefix-caching`, then redo `--mode prefixe`.

A step "holds" when three conditions are met:
- the error rate stays under the target;
- the p95 speed of the slowest request reaches the role's `vitesse_min`;
- the p95 TTFT meets the target (3 s in prefix mode; in cold mode, proportional to the length, up to 45 s at 64K).

### Phase 2: the keys

`--creer-cles` creates one LiteLLM key `bench-vdev-NN` per virtual developer, with `max_parallel_requests` taken from the config, then deletes them at the end. Without this option, everyone shares the master key and fairness between keys is not tested. `--cles file.txt` lets you provide your own keys.

### Phase 3: run it inside the docker network

TEI and the reranker have no published port, neither on the test PC nor on Spark 1. So the phase is run with the MCP server's image (add `--profil spark` on the Spark):

```bash
docker compose run --rm --no-deps -v ./bench:/b/bench -w /b mcp-docs python -m bench rag
```

The recall@5 questions are in [donnees/questions_rag.jsonl](donnees/questions_rag.jsonl): 28 questions in French on the GlobalPlatform Card Specification v2.3.1 (Public Release), the only document of `docs-internes` published openly; the licensed ISO/IEC 7816 and 14443 standards and the internal materials are excluded. Each line gives the expected file (`source`, a piece of the name) and the PDF page (`page`, an integer, as in Qdrant); a question counts as found if one of the top 5 chunks comes from that file and that page. `reponse` (answer) is for review. The old examples on the repository's fictitious standard are in [donnees/questions_rag_exemple.jsonl](donnees/questions_rag_exemple.jsonl), used by the tests.

### Phase 4: thermal probes

Launch one probe per Spark **from another machine** (a workstation), so that the log survives a shutdown:

```bash
ssh admin_spark4c7c@192.168.8.106 python3 - --periode 10 < bench/sonde_noeud.py > bench/resultats/sonde-spark1.csv
```

```bash
ssh admin_spark19e5@192.168.8.194 python3 - --periode 10 < bench/sonde_noeud.py > bench/resultats/sonde-spark2.csv
```

Then analyze the logs:

```bash
python3 -m bench thermique bench/resultats/sonde-*.csv
```

### Phase 5: failures

Each scenario of the config displays its instruction: you cause the failure and press Enter. With `--executer`, the suite itself runs the scenario's `commande`, when it has one (on the test PC: stopping vLLM, restarting LiteLLM; on the duo: restarting vLLM, Spark 2's `ray-worker` over ssh, and LiteLLM with Postgres). The duo has no fallback model: we measure the time to recovery, to be kept under 10 minutes. Pass `--cle <user key>` to check that a real key survives the restart of LiteLLM and Postgres.

### Phase 7: internal tickets

On the duo, run the tickets **from a workstation** where OpenCode is configured towards the Spark (`installer-opencode.sh`). The vision questions (`--vision`) go through LiteLLM: run them on Spark 1, with a model profile that reads images (Nemotron 3.5 Super VL).

Each folder of [donnees/taches/](donnees/taches/) contains:
- a `tache.toml` with the instruction, the verification command, the protected files and the checks;
- a `depot/` with the starting code.

[tampon-circulaire](donnees/taches/tampon-circulaire/) (circular buffer) is a C example. Add 15 to 20 closed tickets from your history: SPI or I2C drivers, ISRs, porting, timing bugs.

For each ticket, the suite:
1. copies the repository into a temporary folder;
2. runs `opencode run --auto`;
3. restores the protected files to their original state (an agent that modifies the tests is flagged);
4. decides success with `verifier`, then with the `controles` (checks: no `malloc`, cppcheck…).

⚠ The agent executes its commands without asking: never point `taches` at a real working folder.

## Logs

At the end of the `capacite`, `charge`, `rag`, `pannes` and `limites` phases, the suite copies the logs of the test period into `bench/resultats/journaux/<phase>-<date>/`, with one file per command and a `bilan.json`. It does so even if the phase fails or if you interrupt it with Ctrl+C.

The commands come from the `journaux.commandes` section of the profile. On the duo:
- `vllm` and `litellm`: their logs since the start of the phase;
- `vllm-demarrage`: arguments, prefix cache, MTP, KV memory;
- `spec-decoding`: MTP acceptance rate and prefix cache hit rate;
- `spark2-ray-worker` and `spark2-gpu`: Spark 2, over ssh on the cable;
- `ray`, `gpu`, `memoire`, `conteneurs`: the duo's state;
- `reglages` and `version`: the `VLLM_*` and `DUO_*` variables of `.env` (with `VLLM_API_KEY` masked), and the commit used.

A failing command stops nothing, and its return code is noted in `bilan.json`. To disable collection: `--sans-journaux`. In the phase 3 container, it is skipped automatically.

By hand, for example after an incident:

```bash
python3 -m bench journaux --minutes 120
```

Reread the folder before sending it: LiteLLM's logs may contain key or user names.

## Testing the suite itself

A fake server imitates vLLM, LiteLLM, TEI and Qdrant, which makes it possible to validate all phases without a GPU (about 1 minute):

```bash
python3 -m unittest bench.tests.test_bench -v
```
