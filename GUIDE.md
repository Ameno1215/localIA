# Local AI guide

This guide explains how the local AI platform works and how to use it day to day: coding with an agent, querying the internal standards, managing access. Everything runs on our machines, without sending data over the internet.

Today, the platform runs on a test PC (RTX 4060, 8 GB of VRAM). It is designed to move as is to the DGX Spark, with a larger model. Section 8 describes this move.

> Note: file, script and folder names (`docs-internes/`, `creer-cle-utilisateur.sh`…), some option names (`--serveur`, `--contexte`…) and some interface labels (the panel's buttons) are in French and are quoted as they are, with a translation where needed.

---

## 1. Overview

### The principle

The coding agent runs **on the developer's workstation**: it reads and modifies your files and runs your commands on your side. Only the model (the "brain") runs on the server. Only text travels between the two: the request and the answer.

```
 Developer workstation                           Server (test PC, then DGX Spark)
 ┌────────────────────────────────┐              ┌───────────────────────────────────────────┐
 │ OpenCode (terminal)            │   requests   │ LiteLLM :4000  keys, quotas, queue        │
 │  - reads / writes YOUR files   │ ───────────> │   └─> vLLM :8000  model "qwen-local" (GPU)│
 │  - runs YOUR tests, git, etc.  │   (text)     │                                           │
 │  - shows diffs, chat           │ ───────────> │ MCP docs-internes :9901  standards search │
 └────────────────────────────────┘              │   └─> Qdrant + bge-m3 + reranker          │
                                                 │ Open WebUI :3000  chat in the browser     │
                                                 └───────────────────────────────────────────┘
```

### The building blocks

| Component | Role | Port |
|---|---|---|
| **vLLM** | Runs the language model on the GPU. It processes several requests in parallel and queues the others. | 8000 (local) |
| **LiteLLM** | Single entry point to the models. It gives each person an API key, applies quotas and records usage. | 4000 |
| **Postgres** | LiteLLM's database: keys, users, usage. | internal |
| **Qdrant** | "Vector" database: stores the chunks of your indexed documents for search. | 6333 (local) |
| **TEI bge-m3** | Turns a text into a vector (embedding), to find passages about the same subject. Runs on CPU. | internal |
| **TEI reranker** | Among the passages found, keeps those that really answer the question. Runs on CPU. | internal |
| **MCP docs-internes** | Tool server for the agents. Its main tool, `rechercher_docs`, searches the standards. | 9901 |
| **Open WebUI** | Chat in the browser, with one account per person and conversation history. | 3000 |
| **OpenCode** | Coding agent in the terminal, the local equivalent of Claude Code. **It is the main tool for coding.** | on the workstation |
| **Web panel** | Starts and stops the services, shows their state and recalls the commands. | 7000 (local) |

### The path of a question about the standards

1. You ask the agent: "What does the standard say about logs?".
2. The agent calls the `rechercher_docs` tool.
3. bge-m3 finds the 20 closest passages in Qdrant.
4. The reranker keeps the 5 best.
5. The model writes the answer from those passages and cites the source (file, page).

### The path of a code change

1. You ask OpenCode: "Add a score to the game".
2. OpenCode reads your files locally.
3. It sends the request and the useful content to the model.
4. The model answers with actions: modify such file, run such command.
5. OpenCode shows you the diff and waits for your approval.
6. It applies the change on your disk and runs the tests on your side.

---

## 2. The models

| Name (as seen by clients) | What it is | Where |
|---|---|---|
| `qwen-local` | The main language model: chat, code, tool calls. On the test PC, it is **Qwen3.5-4B** quantized to 4-bit AWQ, with a 64K-token context and reasoning enabled. | vLLM, GPU |
| `normes` | The same model, plus a LoRA adapter trained on the standards. **Not available yet** (see section 6). | vLLM, GPU |
| `bge-m3` | Embedding model for document search. It cannot chat. | TEI, CPU |
| reranker `bge-reranker-v2-m3` | Sorts the passages found by relevance. It is not exposed to clients. | TEI, CPU |

Clients only see **names**. The real model behind `qwen-local` can change (a Qwen 4B on the test PC, Nemotron 3.5 Super 120B on the Spark) without changing anything for users. The name `qwen-local` is historical: it does not necessarily designate a Qwen model.

### Changing model

1. Put the weights in `models/<folder>`.
2. In `.env`, set:
   - `VLLM_MODEL=<folder>`;
   - `VLLM_MAX_MODEL_LEN`, the context size;
   - `VLLM_TOOL_PARSER`, the tool-call format of the model's family (`hermes` for Qwen3-4B, `qwen3_xml` for Qwen3.6 and 3.8, per NVIDIA);
   - `VLLM_EXTRA_ARGS`, the model's own options.
3. Restart vLLM: **Redémarrer** (Restart) button on the panel's `vllm` card, or `docker compose up -d vllm`.
4. Check in the logs that it starts, and note the `GPU KV cache size` line.

**History on the test PC:**
- **Qwen3-4B-Instruct-2507 FP8:** 20K context at most, and often broken code in agent mode.
- **Qwen3.5-4B AWQ:** 64K context, a complete and tested game on the first try. This is the model kept.

The old model stays in `models/` (13 GB). You can delete its two folders if you need space.

**On the Spark**, do not set these variables by hand: use the model profiles (section 8, "Trying other models").

---

## 3. Starting and stopping

### The web panel (the simplest)

Launch it, then open http://localhost:7000:

```bash
./scripts/panneau.sh
```

- **Quick modes:**
  - *Tout démarrer* (Start everything);
  - *Mode chat*: model and Open WebUI;
  - *Mode agent de code* (coding agent mode): model, RAG and tools;
  - *Mode fine-tuning*: frees the GPU;
  - *Tout arrêter* (Stop everything).
- **One card per service:** its state, its RAM and CPU, and the buttons Démarrer (Start), Arrêter (Stop), Redémarrer (Restart), Logs and Ouvrir (Open).
- **Gauges:** GPU and RAM usage.

The panel is only accessible from the PC itself.

### From the command line

Commands are run from the project folder.

| Action | Command |
|---|---|
| Start everything | `docker compose up -d` |
| Service status | `docker compose ps` |
| Stop everything (nothing is lost) | `docker compose stop` |
| Stop a single service | `docker compose stop vllm` |
| Restart a service | `docker compose restart litellm` |
| Read the logs | `docker compose logs -f vllm` |

vLLM takes **1 to 2 minutes** to start. It is ready when the panel card shows "En marche" (Running), or when `curl -s localhost:8000/health` answers.

When the PC restarts, the services come back on their own, except those you stopped with `stop`. The web panel, however, must be relaunched by hand.

**Do not use** `docker compose down -v`: the `-v` erases the accounts, the keys and the document index.

---

## 4. Coding with the agent (OpenCode)

OpenCode is a coding agent in the terminal. It works like Claude Code:
- you talk with it;
- it reads and modifies your project's files;
- it runs commands (tests, git, your program);
- it shows you each change and waits for your approval;
- the conversation continues from one request to the next.

### Install on a workstation (once)

Prerequisites: Node.js 20 or later (already present on the test PC via nvm), and preferably ripgrep.

```bash
sudo apt install ripgrep
```

1. **Create your personal key.** The admin does it, on the server. The key is shown only once: keep it.
   ```bash
   ./scripts/creer-cle-utilisateur.sh first.last
   ```
2. **Install and configure OpenCode.** The script asks for the key, then checks that it works.
   ```bash
   ./scripts/installer-opencode.sh
   ```
3. **Open a new terminal**, or run `source ~/.bashrc`.

The script:
- installs OpenCode 1.18.33;
- saves your key in `~/.config/ia-locale/env` (readable by you only);
- writes the config `~/.config/opencode/opencode.json`, which points to the model and to the search in the standards.

You can rerun it at any time to update the config.

### First session

1. **Go to your project**, preferably a clean git repository, with no change in progress:
   ```bash
   cd my-project
   ```
2. **Copy the instructions template**, then adapt it (test command, files not to touch):
   ```bash
   cp ~/Documents/IA\ locale/clients/AGENTS.md .
   ```
3. **Launch the agent:**
   ```bash
   opencode
   ```

Write your request and confirm. When the agent wants to modify a file or run a command, it shows the diff or the command and asks for permission. Accept or refuse, then continue with your next request in the same conversation.

**Useful shortcuts in OpenCode:**

| Command | Effect |
|---|---|
| `/undo` | Undoes the agent's last change |
| `/redo` | Restores what was undone |
| `/new` | Starts a new conversation |
| `/sessions` | Resumes a previous conversation |
| `/compact` | Summarizes the conversation to free up context, useful when it gets long |
| `/models` | Chooses the model (`qwen-local`, or `normes` later) |
| `Tab` | Switches between the *build* agent (modifies files) and the *plan* agent (thinks without modifying anything) |
| `/exit` | Quits |

### In a single command (no interface)

```bash
opencode run "Add a test for the verifier function"
```

- `--continue` (or `-c`) continues the last conversation. Example: `opencode run -c "The test fails, fix it"`.
- `--auto` automatically allows changes and commands. **Reserve it for a test project**, because the agent no longer asks you anything.

### Phrasing requests well (small model)

With a 4B model, quality depends a lot on how precise the request is.

- **One request at a time.** Five small steps beat one "build me the whole application".
- **Name the files and functions.** For example: "In `jeu.py`, the function `verifier(proposition, secret)` must return `'plus'`, `'moins'` or `'gagné'`" (the game's "higher", "lower" or "won" results).
- **Always ask to run the tests**, giving the exact command.
- **Paste the exact error** when something crashes: "Here is the error: … Fix it and rerun the tests".
- **Always check the real result** (`git diff`, the tests, the program). An agent can announce "it's done" when it is not.

Real example on the test PC (project `~/projets/jeu-test`):
1. **First request:** "Create jeu.py: a game where the computer picks a number between 1 and 100 and the player must guess it… Create test_jeu.py with 3 pytest tests, then run python3 -m pytest -q." In 30 seconds, it produced a complete, playable game, and the 3 tests passed.
2. **Second request (`-c`):** "If I type q, the program crashes. Fix it and rerun the tests." In 25 seconds, the bug was fixed and verified by the agent itself.

### Searching the standards from the agent

OpenCode has access to the `rechercher_docs` tool. The `AGENTS.md` file asks it to use it whenever a question touches a standard. You can also ask for it explicitly: "Search our standards for what concerns logging, then check whether `jeu.py` complies".

Each answer ends with a **Sources** section: one line per cited excerpt, with a link. For a PDF, the link opens the document directly at the right page (`…/docs/norme.pdf#page=12`); for other formats, it opens the excerpt used. In the terminal, Ctrl+click (Cmd+click on Mac) on the link opens it in the browser.

To see the searches it actually makes:

```bash
docker compose logs -f mcp-docs
```

---

## 5. Internal standards and documents (RAG)

1. **Add your documents.** Drop the files (PDF, DOCX, MD, TXT) in `docs-internes/` (on the Spark: `WS_DIR/docs-internes/`, or the folder chosen by `DOCS_DIR` in `.env`). Subfolders are accepted.
2. **Run the indexing.** From the panel: **Documents** section, **Indexer les nouveautés** (Index new files) button (live log, `mcp-docs` restarted at the end, which makes step 3 unnecessary). Or from the command line, with agent mode running. Only new or modified files are processed:
   ```bash
   docker compose exec mcp-docs python ingest.py
   ```
3. **Restart the MCP server** when you have added or renamed files: the list of documents, which the model reads to decide whether to search, is only built at startup.
   ```bash
   docker compose restart mcp-docs
   ```
4. **To reindex everything** (for example after deleting files):
   ```bash
   docker compose exec mcp-docs python ingest.py --reset
   ```
5. **Check what is found** for a question:
   ```bash
   docker compose exec mcp-docs python -c "from server import rechercher_docs; print(rechercher_docs('my question', 3))"
   ```

Documents are split into chunks of about 1,200 characters.

**Tables and images.**
- **Word tables** are converted to Markdown tables, in place in the text. A long table is cut into blocks that repeat the header row: each chunk keeps the column names.
- **"Text" PDF tables** (selectable with the mouse) are read as text: the content is found, but the column layout is lost.
- **Images** (PDF and Word: table as an image, diagram, screenshot, scanned page) are transcribed by the active LLM, if it reads images. This is the case of the default model, Nemotron 3.5 Super **VL**. The resulting text (Markdown table, diagram description, page text) is indexed at the image's page and cited like the rest. Small images (under 100 pixels on a side: icons, bullets), repeated images (header logo) and those the model judges decorative are ignored.
- **Duration:** a few seconds per image (about 50 tokens/s). During this time the indexing occupies one of vLLM's 8 generation slots: for a big standard full of figures, rather run it outside working hours.
- **Model without vision** (Lightning, Qwen…): images are counted as "pending" and the text is indexed anyway. At the next `ingest.py` run with a vision model, the documents concerned are picked up automatically. `--sans-images` (no images) forces this behaviour (so as not to call on the LLM).
- Lines marked `!` flag what was not read: image not decoded, page without text, truncated transcription.

After the update that added image reading, rebuild the container (`docker compose up -d --build mcp-docs`). The first `ingest.py` then reindexes all documents once, images included.

The `NORME-DEV-001` file is a **fictitious example**. Replace it with your real standards.

---

## 6. Other uses

### Chat in the browser (Open WebUI)

1. Launch the *Mode chat* from the panel, then open http://localhost:3000.
2. Create your account. The first account created becomes administrator.
3. The search in the standards (`docs-internes`) is declared by default and open to all accounts. On an installation older than this setting, it is only visible to admins: open it to everyone with
   ```bash
   docker compose exec open-webui python3 -c "
   import sqlite3, json
   db = sqlite3.connect('/app/backend/data/webui.db')
   (v,) = db.execute(\"select value from config where key='tool_server.connections'\").fetchone()
   conns = json.loads(v)
   for c in conns:
       if (c.get('info') or {}).get('id') == 'docs-internes':
           c.setdefault('config', {})['access_grants'] = [{'principal_type': 'user', 'principal_id': '*', 'permission': 'read'}]
   db.execute(\"update config set value=? where key='tool_server.connections'\", (json.dumps(conns),))
   db.commit()
   "
   docker compose restart open-webui
   ```
4. **Clickable sources (admin, once).** Install the filter `services/open-webui/filtre_sources.py`: *Admin panel > Functions > +*, paste the file's content, save, then enable the function and make it **Global** (⋯ menu). The `[a1b2c3d4]` references in the answers become numbered links `[1]`, `[2]`… followed by the list of sources. A click opens, in a new tab, the PDF at the right page (or the excerpt for a Word file or a text file); the "extrait" (excerpt) link next to it shows the exact passage used. After an update of the file, paste it again in place of the old one.

---

## 7. Several users

- **One key per person:** `./scripts/creer-cle-utilisateur.sh first.last`. By default, the key allows 2 parallel requests and 60 per minute. The limits are set in the script.
- **Usage tracking:** http://localhost:4000/ui, with the master key (`LITELLM_MASTER_KEY` in `.env`).
- **Queue:** vLLM processes `VLLM_MAX_SEQS` requests at a time (2 on the test PC, 8 planned on the Spark). The next ones wait their turn, without error.
- **The master key is reserved for the admin.** Never give it out: each person must have their own key.

---

## 8. Moving to the DGX Spark

> The files are ready, but **not yet tested on the Spark**. Points marked ⚠ are to be verified on site.
>
> **Complete step-by-step, from copying the project to verification, with the likely failures: [SPARK-PREMIER-DEMARRAGE.md](SPARK-PREMIER-DEMARRAGE.md).** The steps below are its summary.

### Server side (on the Spark)

1. **Clone the project** on the Spark into `/home/admin_spark4c7c/data/ws/ia-locale` (`git clone -b spark …`, see the step-by-step; Docker is already installed and configured, `./scripts/00-prerequis.sh` only checks), then copy the standards PDFs separately into the data folder (`WS_DIR/docs-internes/`): they are not in git.
2. **Prepare the configuration:**
   ```bash
   ./scripts/preparer-env-spark.sh spark1.lan /home/admin_spark4c7c/data/ws
   ```
   The script generates the secrets, creates the data folders (`WS_DIR`, for example `/home/admin_spark4c7c/data/ws`) (the LiteLLM master key must start with `sk-`), sets `SPARK_HOSTNAME` and creates `MCP_TOKEN`. The resulting `.env` contains `COMPOSE_FILE`, which makes all `docker compose` commands and the web panel use the Spark config.
3. **Download the Spark's models** (~82 GB, into `WS_DIR/models`), with internet or from a transfer disk:
   ```bash
   ./scripts/01-telecharger-modeles.sh --spark
   ```
4. **Start the stack:**
   ```bash
   docker compose up -d
   ```
   The web panel (`./scripts/panneau.sh`) listens on the Spark's `127.0.0.1:7000`. From your workstation: `ssh -L 7000:localhost:7000 <user>@<spark>`, then http://localhost:7000.
5. **Wait for vLLM to load the 120B model (75 GB).** It takes 15 to 30 minutes the first time, and the command `docker compose logs -f vllm` shows the progress.
6. **Check that everything answers**: chat, tool calls, throughput, embeddings and reranker.
   ```bash
   ./scripts/02-verifier-spark.sh
   ```
   Expected: 5 OK lines. Throughput must be clearly above the PC's (45 tok/s): NVIDIA measures 51 tok/s for this model on Spark, for a single code request (the script measures one too, with prefill counted, so slightly less). If a line fails, see section 9.
7. **Create the Open WebUI admin account right away**: open `https://<SPARK_HOSTNAME>:8443` and sign up. **The first account created becomes administrator**, and the page is reachable by the whole network, so do it before announcing the server to the team. Then add the standards MCP (section 6).
8. **Retrieve Caddy's internal HTTPS certificate**, to distribute to workstations (otherwise the browser shows a warning):
   ```bash
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./spark-ca.crt
   ```

What the `docker-compose.spark.yml` override changes compared with the PC:
- **Model:** `Nemotron 3.5 Super VL 120B-A12B` NVFP4 (NVIDIA, released 15/10/2026), the largest Nemotron 3.5 that fits on a 128 GB Spark. Text and images, 262,144 tokens of context, 8 parallel requests. The Spark does not have to look like the test PC: it takes the best model it can carry.
- **vLLM settings:** those of NVIDIA's **official recipe** for the model ([local-ai-inference-recipes](https://github.com/NVIDIA/local-ai-inference-recipes) repository, validated on 15/10/2026 on a Spark with driver 580 and CUDA 13.0). One profile per model in `config/modeles-spark/`. The container also receives the settings that NVIDIA puts in all its recipes: 16 GB of shared memory, unlimited locked memory, compilation caches kept in `WS_DIR/cache/` (faster later startups).
- **vLLM image:** `eugr/spark-vllm:nightly-20261015` (community ARM64 image cited by the NVIDIA recipe, pinned tag) for the default model. Adjustable with `VLLM_IMAGE`; each profile indicates its recipe's image. The web panel shows the Spark's unified memory through the RAM gauge.
- **Embeddings and reranker:** served by vLLM on the GPU, because TEI does not exist for ARM64.
- **Network access:** only **Caddy** (HTTPS) is reachable from the network. Port 443: LiteLLM on `/` (for OpenCode) and the search in the standards on `/mcp`, protected by the team token. Port 8443: **Open WebUI**, the web chat, to open at `https://<SPARK_HOSTNAME>:8443`. Everything else only listens locally.
- **MCP server:** it only exposes `rechercher_docs` (`OUTILS_CODE=0`). The file and command tools must never be reachable over the network.

### Workstation side (each developer)

1. **Create their key** on the Spark:
   ```bash
   ./scripts/creer-cle-utilisateur.sh first.last
   ```
2. **Run the installation on their workstation**, with the Spark's address:
   ```bash
   ./scripts/installer-opencode.sh --serveur https://spark1.lan --contexte 262144 --mcp https://spark1.lan/mcp --jeton-mcp <token> --ca ./spark-ca.crt
   ```

This is the only difference with the test PC: `opencode` is used in exactly the same way.

### Trying other models

Each model needs its own settings (vLLM image, tool-call format, options). They are stored in a **profile** per model, in `config/modeles-spark/`. The script `scripts/modeles.py` reads the official recipes from [recipes.vllm.ai](https://recipes.vllm.ai) ("DGX Spark" filter) to create them, so nothing has to be copied by hand.

```bash
./scripts/modeles.py lister                      # known profiles, downloaded or not, active model
./scripts/modeles.py chercher nvidia             # models whose recipe is verified for the Spark (optional filter)
./scripts/modeles.py ajouter nvidia/Qwen3.8-27B-NVFP4   # creates the profile of a model from the list
./scripts/modeles.py utiliser qwen3.8-27b-nvfp4  # downloads if needed, updates .env, restarts vLLM
./scripts/02-verifier-spark.sh                   # tests chat, tools, throughput
```

To compare two models: `utiliser` the first, run `02-verifier-spark.sh` and note the throughput, then do the same with the second. Clients have nothing to change, the name stays `qwen-local`.

Profiles provided (list reviewed on 21/10/2026 from Hugging Face, aligned with the official NVIDIA recipes). "Throughput" = code generation, a single request, measured by NVIDIA on a DGX Spark:

| Profile | Type | Memory | Throughput | Worth knowing |
|---|---|---|---|---|
| `nemotron-3.5-lightning-30b-a3b-nvfp4` | MoE, 3 B active | 18 GB | 144 tok/s | The fastest. Pinned community image, DSpark draft |
| `qwen3.6-35b-a3b-nvfp4` | MoE, 3 B active | 21 GB | 124 tok/s | Former default model: fast, fallback if Nemotron Super causes problems. NVIDIA NGC container |
| `bolt-74b-a9b-24gb` | Hybrid MoE, 9 B active, 74 B total | 24 GB | 89 tok/s | Designed for local agents. Pinned community image, LiLiCorr draft |
| `qwen3.6-35b-a3b-fp8` | MoE, 3 B active | 42 GB | not measured | 8-bit version of Qwen3.6: more faithful, a bit slower |
| `ornith-1.5-122b-nvfp4` | MoE, 122 B | ~70 GB | not measured | **Experimental**: published on 20/10, scores announced by the publisher, no Spark validation. MIT license |
| `nemotron-3.5-super-vl-120b-a12b-nvfp4` | MoE, 120 B, 12 B active | 75 GB | 51 tok/s | **Default model.** The most capable. Text and images. Pinned community image, LiLiCorr draft. Takes most of the memory |
| `qwen3.8-flash-next-fp4-local` | MoE, 125 B total, 6 B active | ~100 GB | 38 tok/s | **To aim for ~90% of the memory.** Pinned community image and less isolated container required by the recipe |
| `qwen3.8-27b-nvfp4` | Dense, 27 B | 32 GB | 37 tok/s | Model recommended by the NVIDIA vLLM playbook. NGC container, DFlash draft |

**Filling the memory does not make things faster**: models of 75 to 100 GB, including the default model, are about 3 times slower than the MoEs with 3 B active (Lightning, Qwen3.6). They answer better, but more slowly. With several users, the per-person throughput drops further.

Ruled out after review: DeepSeek V4.1 Flash (765 GB), GLM-5.3 (328 GB minimum) and Kimi K3 (2.8 TB) do not fit on a Spark; Mistral Medium 3.5 128B is a dense model (about 90 GB read for every word, hence very slow); Kolibri 1 only handles German and English; Step 3.7 Flash (117 GB) leaves no margin.

**Using ~90% of the memory.** The NVIDIA recipes reserve 0.8 for vLLM (`VLLM_GPU_UTIL`), but with the model alone. Here, the full stack (system, embeddings and reranker, Open WebUI, databases) already takes ~30 GiB when vLLM starts: the profiles therefore reserve 0.74 (measured on the Spark, 0.8 refuses to start). One large model at a time, and nothing else heavy on the GPU. Other large models to compare with the default model: `qwen3.8-flash-next…`, then `ornith…` (the newest and least validated). Compare each with `02-verifier-spark.sh` and on your real tasks.

Where to find other models:
- **`chercher`** (search): the most reliable source, because each listed model has a settings recipe tested on the GB10.
- **`nouveautes`** (new releases): the latest models published on Hugging Face by an author (`./scripts/modeles.py nouveautes nvidia`). A model of the week often has no recipe yet: the profile is then written by hand from its model card (template: `bolt-74b-a9b-24gb.env`).
- **Hugging Face**: NVIDIA's NVFP4-format models are in the [nvidia](https://huggingface.co/nvidia) organization. A model without a GB10 recipe is not refused, but its settings must be found by hand.
- **NVIDIA**: the [Spark playbooks](https://build.nvidia.com/spark) and the developer forum announce the validated models.

Useful rules:
- **How far to go up:** the 128 GB are shared with the system, the Docker services and the embeddings (about 10 GB). A model up to ~85 GB of "min. memory" is realistic. Beyond that (DeepSeek V4, 170 GB) two Sparks are needed.
- **Bigger is not faster.** For every word generated, the Spark rereads the active parameters in memory, and its bandwidth (about 270 GB/s, order of magnitude) limits the speed. A MoE with 3 B active therefore generates much faster than a 120 B model with 12 B active, and a dense 27 B model is even slower.
- **What extra memory brings:** either a more capable model (120 B in 4 bits), or the same model with better precision (8 bits instead of 4). Compare with `02-verifier-spark.sh` and on your real tasks, not only on size.

The weights are downloaded with internet, then everything runs offline. A LoRA trained on one model does not work with another: retrain it after a change.

### Later

- **Second Spark:** two ways to use it, detailed in [SPARK-DUO.md](SPARK-DUO.md). Either a full model on each Spark (uncomment the second `qwen-local` entry in `config/litellm.yaml`, LiteLLM spreads the load), or a single larger model split across both, linked by the QSFP cable.
- **Annex server:** LiteLLM, Open WebUI, embeddings, databases, MCP and Prometheus can run on an x86 machine without a GPU, to give about 20 GB of memory back to the model on each Spark ([SERVEUR-ANNEXE.md](SERVEUR-ANNEXE.md), untested).
- **Closed network:** plan a mirror of the `opencode-ai` npm package, ripgrep and the Docker images. The `OPENCODE_DISABLE_*` variables are already set by the install script.
- **LoRA:** it will have to be retrained on the Spark's model. An adapter trained on the 4B does not work with Nemotron Super. If vLLM refuses to start with the LoRA and MTP together, empty `VLLM_SPEC_ARGS`.

### Comparing models: logs, metrics, evaluations

Everything is kept in `WS_DIR` on the Spark, outside the containers (nothing is lost with `docker compose down`). With an annex server, everything is in the server's `WS_DIR`, and the report and the evaluation run there ([SERVEUR-ANNEXE.md](SERVEUR-ANNEXE.md), section 10).

| Data | Where | Retention |
|---|---|---|
| Active profile over time | `WS_DIR/logs/profils.jsonl` (`./scripts/modeles.py historique`) | unlimited |
| One line per LLM request: times, TTFT, tokens, key (never the text) | Postgres, table `LiteLLM_SpendLogs` | 1 year |
| RAG searches: ids, scores, durations, invented references | `WS_DIR/logs/rag/rag-YYYY-MM.jsonl` | unlimited (questions: fingerprint only) |
| Text of RAG questions (if `RAG_LOG_QUESTIONS=texte`) | `WS_DIR/logs/rag/questions-YYYY-MM.jsonl` | `RAG_LOG_RETENTION_DAYS` (90 d) |
| HTTPS access (status, duration, client) | `WS_DIR/logs/caddy/{api,webui}.log` | 90 days |
| vLLM, GPU, machine, Qdrant metrics | Prometheus, `WS_DIR/prometheus/data` | 1 year (20 GB max) |
| 👍/👎 ratings | Open WebUI, `WS_DIR/open-webui/webui.db` | unlimited |
| Fixed evaluations | `WS_DIR/evals/` | unlimited |

- **Report per profile** (one column per model): `./scripts/rapport-modeles.py --depuis 2026-11-01` (`--depuis` = since; `--csv file.csv` for a spreadsheet).
- **Fixed evaluation**: launched at the end of `./scripts/modeles.py utiliser <profile>` (`--sans-eval` to skip it), or by hand with `./scripts/evaluer.py`. Sets in `evals/`: **replace the sample questions of `evals/normes.jsonl` with questions about your real standards** (expected facts as regex, expected source document). The code produced by the model is tested in a container without network.
- **Prometheus**: `http://127.0.0.1:9090` on the Spark (from a workstation: `ssh -L 9090:127.0.0.1:9090 <account>@<spark>`). Examples:
  - TTFT p95 per profile: `histogram_quantile(0.95, sum by (le, profil) (rate(vllm:time_to_first_token_seconds_bucket[5m])))`
  - generated throughput: `sum by (profil) (rate(vllm:generation_tokens_total[5m]))`
  - GPU power: `gpu_puissance_watts`; free unified memory: `node_memory_MemAvailable_bytes`
- After the update, run once `./scripts/modeles.py utiliser <current profile> --sans-eval`: this creates Prometheus's vLLM target (with the `profil` label) and the first line of the history.
- **Privacy**: no prompts in LiteLLM, users identified by their key's fingerprint, reports as aggregates only. Open WebUI, however, keeps complete conversations, readable by an administrator: to be pointed out to users.

---

## 9. Troubleshooting

| Symptom | Cause | Solution |
|---|---|---|
| vLLM restarts in a loop with `operator torchvision::nms does not exist` | Inconsistent vLLM image (the `-cu129` tag of v0.30.0) | Use `vllm/vllm-openai:v0.30.0`, already in place |
| vLLM: `CUDA driver version is insufficient` | NVIDIA driver too old | Driver ≥ 580 (595 installed) |
| vLLM: `invalid loads value` at startup | The JSON quotes of `VLLM_EXTRA_ARGS` were removed | Wrap the JSON in apostrophes: `'{"key":value}'` |
| vLLM: not enough memory for the context | `VLLM_MAX_MODEL_LEN` too large for the VRAM | Lower `VLLM_MAX_MODEL_LEN` or `VLLM_GPU_UTIL` in `.env` |
| No RAM left, PC slow | TEI keeping 10 to 15 GB per instance | Already fixed (`MALLOC_ARENA_MAX`, reduced batches). Check with `docker stats` |
| OpenCode: `401` / key refused | Incomplete or badly pasted key | `curl -s localhost:4000/v1/models -H "Authorization: Bearer $LITELLM_API_KEY"`, then recreate the key and rerun `installer-opencode.sh` |
| `opencode: command not found` | Terminal opened before the installation | `source ~/.bashrc` |
| OpenCode in `run` mode: "permission requested… auto-rejecting" | Changes require your approval, and there is no interface in `run` mode | Use `opencode` (interactive), or `--auto` on a test project |
| The agent announces "it's done" but nothing changed | Small model that describes instead of acting | `git diff`, then ask again naming the file. Follow the tools called with `docker compose logs -f mcp-docs` |
| The agent finds nothing in the standards | Documents not indexed, or agent mode stopped | `docker compose exec mcp-docs python ingest.py`, and check that `mcp-docs`, `qdrant` and `tei-*` are running |
| A table or diagram as an image is not found | Image not transcribed: model without vision, or `ingest.py` run before | Rerun `docker compose exec mcp-docs python ingest.py` with the default model (VL): "pending" images are picked up |
| Spark: vLLM crashes at startup, returns incoherent text, or throughput is very low | GPU kernels poorly supported on GB10 by this vLLM version | In `.env`, empty `VLLM_SPEC_ARGS`, then restart with `docker compose up -d vllm`. If that is not enough: fall back with `./scripts/modeles.py utiliser qwen3.6-35b-a3b-nvfp4`. Likely failures are detailed in [SPARK-PREMIER-DEMARRAGE.md](SPARK-PREMIER-DEMARRAGE.md), section 8 |
| Spark: out of memory while some remains | The disk cache is not released (unified memory) | `sudo sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches'` |

---

## 10. Reference

### Folder tree

```
IA locale/
├── GUIDE.md                    this guide
├── README.md                   quick start
├── SPARK-PREMIER-DEMARRAGE.md  step-by-step first startup on the Spark
├── AUDIT-NVIDIA.md             gaps with the NVIDIA tutorials and recipes
├── docker-compose.yml          the stack (test PC)
├── docker-compose.spark.yml    override for the DGX Spark
├── .env / .env.example         PC settings and secrets (.env is never shared)
├── .env.spark.example          Spark settings
├── config/
│   ├── litellm.yaml            models exposed to clients
│   ├── modeles-spark/          one profile per model testable on the Spark
│   └── Caddyfile.spark         the Spark's HTTPS proxy
├── models/                     model weights (not in git)
├── docs-internes/              your standards and documents (indexed for search)
├── services/mcp-docs/          tool server: server.py (search), ingest.py (indexing)
├── clients/
│   ├── opencode.json           OpenCode config template (used by the install script)
│   └── AGENTS.md               agent instructions, to copy into each project
├── finetune/                   training set generation and LoRA training
├── loras/                      trained adapters
├── panneau/                    web panel (server.py, index.html)
└── scripts/
    ├── 00-prerequis.sh         PC: driver, NVIDIA Container Toolkit (once, sudo); Spark: checks only
    ├── 01-telecharger-modeles.sh   model weights (--spark for the Spark)
    ├── 02-verifier-spark.sh    checks that chat, tools, embeddings and reranker answer
    ├── preparer-env-spark.sh   creates the Spark's .env (generated secrets)
    ├── diagnostic-spark.sh     gathers the Spark's state into a file to send
    ├── modeles.py              Spark models: search, add, use (profiles)
    ├── creer-cle-utilisateur.sh    LiteLLM key for a person
    ├── installer-opencode.sh   OpenCode on a workstation
    └── panneau.sh              launches the web panel
```

### Ports

| Port | Service | Accessible from |
|---|---|---|
| 3000 | Open WebUI | this PC (the Spark: via Caddy, port 8443) |
| 4000 | LiteLLM (models API and `/ui` admin interface) | this PC (the Spark: via Caddy on 443) |
| 6333 | Qdrant (dashboard: `/dashboard`) | this PC |
| 7000 | Web panel | this PC |
| 8000 | vLLM | this PC |
| 9901 | MCP docs-internes | this PC (the Spark: via Caddy, `/mcp`) |

### `.env` variables

| Variable | Role |
|---|---|
| `LITELLM_MASTER_KEY` | LiteLLM admin key |
| `POSTGRES_PASSWORD`, `WEBUI_SECRET_KEY` | Internal secrets |
| `VLLM_MODEL` | Model folder in `models/`, served under the name `qwen-local` |
| `VLLM_MAX_MODEL_LEN` | Maximum context per request, in tokens |
| `VLLM_GPU_UTIL` | Share of the VRAM reserved for vLLM (0 to 1) |
| `VLLM_MAX_SEQS` | Number of requests processed in parallel |
| `VLLM_TOOL_PARSER` | The model's tool-call format |
| `VLLM_EXTRA_ARGS` | vLLM options specific to the model |
| `VLLM_LORA_ARGS` | Enables the `normes` adapter (empty until it is trained) |
| `WS_DIR` | Spark only: folder for container data (models, caches, databases, documents) |
| `DOCS_DIR` | Spark only: folder of the indexed standards (default `WS_DIR/docs-internes`). `./docs-internes` = the project folder |
| `VLLM_IMAGE` | Spark only: vLLM Docker image |
| `VLLM_SPEC_ARGS` | Spark only: MTP speculative decoding (empty to disable it) |
| `MCP_OUTILS_CODE` | 0 (default): only the search in the standards. 1: adds file/command tools on `workspace/` |
| `SPARK_HOSTNAME`, `MCP_TOKEN` | Spark only: server name and team token for the standards |
| `VLLM_API_KEY`, `VLLM_ECOUTE`, `VLLM_API_BASE` | vLLM reachable over the network (annex server, duo): key, listening interface, address seen by LiteLLM. See SPARK-DUO.md |
| `ANNEXE_SSH`, `ANNEXE_DOSSIER`, `IP_SPARK1`, `IP_SPARK2`, `VLLM_GPU_UTIL_FIXE`, `TEI_THREADS`, `RAG_CANDIDATS` | Annex server (everything except vLLM off the Sparks). See SERVEUR-ANNEXE.md |
| `DUO_*` | Spark duo: cable interface and card, addresses of the two Sparks. See SPARK-DUO.md |

### Files on each workstation (created by `installer-opencode.sh`)

| File | Content |
|---|---|
| `~/.config/ia-locale/env` | Your key, the MCP token and the offline options (readable by you only) |
| `~/.config/opencode/opencode.json` | Server, models, search in the standards, permissions |
| `~/.bashrc` | One line that loads `~/.config/ia-locale/env` |
