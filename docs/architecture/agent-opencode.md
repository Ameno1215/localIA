# How the OpenCode coding agent works with our model

> **Date**: 2026-11-20 · **Author**: Antonin (drafted with Claude) · **Status**: up to date (`spark-duo` branch, OpenCode 1.18.33, profile `qwen3.8-flash-next-nvfp4-duo`)

## Context

When you type a request into OpenCode, who decides what the model sees? Do we have to give it the files, or does it find them on its own? How does it know which ones to open, and in what form do they reach the model on the Sparks? This page answers these questions, first in general, then for our installation (LiteLLM, vLLM in duo, Qwen3.8 Flash Next).

OpenCode's internal details (tool names, compaction thresholds) are those of the 1.x versions. They may change from one version to the next: for the exact installed version, the reference remains OpenCode's source code at the `v1.18.33` tag.

## In one sentence

OpenCode is a program **on the workstation** that runs a loop: it sends the model the conversation and the list of its tools, the model answers either with text or with a **tool request** (read a file, search, run a command…), OpenCode runs that tool **locally** and sends the result back to the model, and so on until the model answers without requesting a tool. The model never sees the disk: it only sees what the tools report to it.

## Who does what

```mermaid
flowchart LR
    subgraph poste["Developer workstation"]
        dev([You])
        oc["OpenCode<br/>agent loop, tools, permissions"]
        projet[("Project files<br/>+ AGENTS.md")]
        outils["rg (grep, glob), shell,<br/>LSP servers"]
        sessions[("Recorded sessions<br/>~/.local/share/opencode")]
        dev <--> oc
        oc --> outils --> projet
        oc --> sessions
    end

    subgraph spark1["DGX Spark 1"]
        caddy["Caddy :443"]
        litellm["LiteLLM :4000<br/>key, quotas, log without text"]
        mcp["MCP docs<br/>rechercher_docs"]
        vllm1["vLLM head<br/>chat template, parsers"]
    end

    subgraph spark2["DGX Spark 2"]
        vllm2["vLLM worker"]
    end

    oc -->|"POST /v1/chat/completions<br/>(messages + tools)"| caddy
    oc -->|"/mcp (team token)"| caddy
    caddy --> litellm --> vllm1
    caddy --> mcp
    vllm1 <-->|"TP2 over RoCE"| vllm2
```

What matters:

- **The intelligence is on the Sparks, the action is on the workstation.** The model decides what to do; OpenCode does it, on your machine, with your rights.
- **Nothing is indexed in advance.** OpenCode does not build a vector database of your code (unlike Cursor, for example). It explores the project in each session, like a developer arriving: it lists, searches, opens. Only the **internal standards** go through a vector search, via the MCP tool `rechercher_docs`.
- **The model has no memory.** At each turn, OpenCode resends **the whole** conversation. The session's "memory" is the history OpenCode keeps on the workstation.

## 1. The agent loop

```mermaid
sequenceDiagram
    autonumber
    actor Dev as You
    participant OC as OpenCode (workstation)
    participant LLM as LiteLLM + vLLM (Spark)
    participant FS as Project (workstation)

    Dev->>OC: "The test_score test fails, fix it"
    OC->>LLM: system prompt + AGENTS.md + tools + history + request
    LLM-->>OC: tool call grep("test_score")
    OC->>FS: rg "test_score"
    FS-->>OC: tests/test_jeu.py:42
    OC->>LLM: whole history + grep result
    LLM-->>OC: tool call read("tests/test_jeu.py")
    OC->>FS: read
    OC->>LLM: history + file content
    LLM-->>OC: tool call edit(jeu.py, old, new)
    OC->>Dev: shows the diff, asks for approval
    Dev->>OC: accepts
    OC->>FS: writes the file, gets LSP errors
    OC->>LLM: history + "change applied" (+ diagnostics)
    LLM-->>OC: tool call bash("python -m pytest -q")
    OC->>Dev: asks for approval for the command
    OC->>FS: runs the tests
    OC->>LLM: history + test output
    LLM-->>OC: final text, no tool call
    OC->>Dev: "Fixed, the 3 tests pass"
```

Each arrow towards LiteLLM is **a complete HTTP request**. A simple request like this one easily makes 5 to 15 requests to the model; a larger task makes dozens. This is why **prefill** speed (reading the context) matters as much as generation speed for an agent.

The loop stops when:

- the model answers with text without a tool call (the normal case);
- you refuse a permission or interrupt (`Esc`);
- a step limit is reached, if the agent has one;
- OpenCode detects that the model is going in circles (the same tool call repeated identically several times in a row) and asks you what to do.

### The two main agents

`Tab` switches between two "agents", which are the same model with a different prompt and different rights:

| Agent | What it can do | When to use it |
|---|---|---|
| **build** (default) | All tools: read, search, modify, run commands | Do the work |
| **plan** | Read and search; modifications and commands refused or subject to approval | Understand code, prepare an approach before touching files |

The main agent can also delegate a sub-task to a **sub-agent** (`task` tool): a separate conversation, with its own context, which only returns a summary. Handy for a broad exploration, because the dozens of files read by the sub-agent do not fill the main conversation's context.

## 2. The context: who sets it?

Both. One part is **always sent**, one part comes **from you**, and the rest, often the biggest, is **chosen by the model** as the loop goes.

| Origin | What is sent | Who decides |
|---|---|---|
| **Always there** | OpenCode's system prompt (role, style, tool usage rules), adapted to the model's family | OpenCode |
| | Environment block: working folder, git repository or not, system, date | OpenCode |
| | Instructions: the project's `AGENTS.md` (found by going up from the current folder), `~/.config/opencode/AGENTS.md` if it exists, and the `instructions` list of `opencode.json` | You, once and for all |
| | Description of each available tool (name, when to use it, parameters in JSON Schema), including MCP tools | OpenCode + `opencode.json` |
| **You, at each request** | Your request | You |
| | Files cited with `@path/to/file`: their content is read and attached automatically | You |
| | Pasted images, the output of a command run with `!command` | You |
| **The model, as the loop goes** | Results of `list`, `glob`, `grep`, `read`, `bash`, `rechercher_docs`… | The model |
| **Session memory** | The whole history: requests, answers, tool calls and their results | Accumulated, then pruned or summarized (section 4) |

So: **you do not have to give the files**, the agent knows how to find them. But giving it the right files with `@` saves it turns (and time), and keeps it from going down a wrong track. With a local model, it is often the difference between an answer in 20 seconds and one in 2 minutes.

## 3. How it knows which files to take

It does not "know": it **searches**, exactly like you in an unfamiliar project. The choice comes from the model, guided by three things: your request, the tool descriptions, and `AGENTS.md`.

### The read and search tools

| Tool | What it does | What the model receives |
|---|---|---|
| `list` | Lists a folder (ignoring `node_modules`, `.git`, `dist`…) | A tree |
| `glob` | Finds files by pattern (`**/*.py`, `src/**/test_*.py`), via ripgrep | A list of paths |
| `grep` | Searches a regular expression in the content, via ripgrep | The lines found with path and line number |
| `read` | Reads a file, by default up to 2,000 lines, with a possible offset for big files | The content with line numbers |
| `bash` | Any command (`git log`, `tree`, `pytest`…) | The output, truncated if too long |
| `docs-internes_rechercher_docs` | Search in the internal standards (MCP server on the Spark) | The most relevant excerpts, with their source |

ripgrep respects `.gitignore`: files ignored by git are also invisible to `grep` and `glob`. This is generally what you want (no `venv/`, no build), but a generated file that you want it to read must be cited explicitly.

### The model's typical approach

1. **Locate**: `list` or `glob` to see the structure, or directly `grep` on a word from the request (function name, error message, test name).
2. **Read**: `read` on the two or three files found, often only the useful part of a big file.
3. **Broaden if needed**: follow an import, look for a function's callers with `grep`.
4. **Modify**: the `edit` tool replaces an exact passage with another (it fails if the passage does not exist, which avoids blind overwriting). `write` rewrites a whole file. OpenCode refuses to modify a file that the model has not read, or that has changed since.
5. **Verify**: run the tests with `bash`, read the output, start over.

### The role of AGENTS.md

`AGENTS.md` is injected into the system prompt **at every request**. It is the best place to spare it the exploration: where the code is, where the tests are, which command runs them, what not to touch. Our template ([clients/AGENTS.md](../../clients/AGENTS.md)) already contains the general rules; the "This project" part has to be filled in for each repository. A few lines of project map ("`src/api/`: FastAPI routes, `src/metier/`: calculation rules") save several `list`/`grep` turns in each session.

Since it is resent with every request, it must be kept **short**: each line costs tokens at every turn.

### The role of the LSP

OpenCode starts in the background the language servers (LSP) it finds for the project's languages (Pyright, typescript-language-server, gopls…). It mainly uses them **after a modification**: the errors the LSP reports on the modified file (missing import, unknown variable, type error) are added to the result of the `edit`/`write` tool. The model therefore sees right away that it broke something, without waiting for the tests.

In our setup, `OPENCODE_DISABLE_LSP_DOWNLOAD=1` (set by `installer-opencode.sh`) prevents OpenCode from downloading these servers: only those **already installed** on the workstation are used. To benefit in Python, install Pyright on the workstation (`npm install -g pyright`).

## 4. How all this is transmitted to the model

### The request

OpenCode talks to LiteLLM with the OpenAI protocol (`@ai-sdk/openai-compatible` package). Each turn is a streaming `POST https://spark1.lan/v1/chat/completions`, of this shape (simplified):

```json
{
  "model": "qwen-local",
  "stream": true,
  "max_tokens": 32768,
  "messages": [
    { "role": "system", "content": "You are opencode… <env> folder, git, OS, date </env> … content of AGENTS.md" },
    { "role": "user", "content": "The test_score test fails, fix it" },
    { "role": "assistant", "content": null,
      "tool_calls": [{ "id": "c1", "type": "function",
        "function": { "name": "grep", "arguments": "{\"pattern\":\"test_score\"}" } }] },
    { "role": "tool", "tool_call_id": "c1", "content": "tests/test_jeu.py:42: def test_score():" },
    { "role": "assistant", "content": null,
      "tool_calls": [{ "id": "c2", "type": "function",
        "function": { "name": "read", "arguments": "{\"filePath\":\"tests/test_jeu.py\"}" } }] },
    { "role": "tool", "tool_call_id": "c2", "content": "1\timport pytest\n2\tfrom jeu import verifier\n…" }
  ],
  "tools": [
    { "type": "function", "function": { "name": "read", "description": "Reads a file from the local filesystem…",
      "parameters": { "type": "object", "properties": { "filePath": { "type": "string" }, "offset": {}, "limit": {} } } } },
    { "type": "function", "function": { "name": "docs-internes_rechercher_docs", "description": "…", "parameters": {} } }
  ]
}
```

Files are therefore **not sent separately**: a file that is read becomes the text of a `tool` message, in the middle of the conversation. It stays there for the following turns, until it is pruned or summarized.

### What vLLM does with it

The model does not understand OpenAI's JSON: it only reads text. vLLM translates in both directions.

1. **Outbound: the chat template.** vLLM applies the template (chat template) shipped with the Qwen model. It turns `messages` and `tools` into one long text: the tool descriptions are inserted in the system prompt, each message is wrapped in its tags (`<|im_start|>user …`), tool results are placed in `<tool_response>` blocks.
2. **The model generates** first its reasoning between `<think>…</think>`, then either text or a tool call in Qwen's XML format:
   ```
   <tool_call>
   <function=read>
   <parameter=filePath>tests/test_jeu.py</parameter>
   </function>
   </tool_call>
   ```
3. **Return: the parsers.** `--reasoning-parser qwen3` puts the reasoning in a separate field (`reasoning_content`), which OpenCode's interface displays as "thinking". `--tool-call-parser qwen3_xml` (with `--enable-auto-tool-choice`) recognizes the `<tool_call>` block and converts it into clean JSON `tool_calls`, with `finish_reason: "tool_calls"`. This is the signal that tells OpenCode "run a tool and call me back".

If the parser does not match the model's format, the agent is broken in a misleading way: the tool call arrives as raw text in the answer, OpenCode does not run it, and the conversation stops. It is the first suspect when changing model (see the profiles in [config/modeles-spark/](../../config/modeles-spark/)).

LiteLLM, in between, does not touch the content: it checks the key, applies the quotas, removes the parameters vLLM does not know (`drop_params: true`), cuts a request after 600 s, and writes a log line **without the text** of prompts or answers (`store_prompts_in_spend_logs: false`).

### The prefix cache: why resending the whole history is not that costly

Since each turn resends the whole conversation, the 10th turn of a session can be 60,000 tokens, when only 2,000 tokens are new (the last tool result). With `--enable-prefix-caching` (in our profile), vLLM keeps in memory the computation already done on the identical beginning of the conversation and only computes the new end. This is what makes an agent usable on a local model.

This cache is lost when the beginning of the conversation changes: after a compaction, after a change of `AGENTS.md` or of model mid-session, or when vLLM's memory is taken by other requests and the cache is evicted. The next turn then rereads the whole context, and is noticeably slower. Since our model is hybrid (Mamba + attention layers), cache reuse also depends on vLLM's support for this type of model: to check in the logs ("prefix cache hit rate") during the load tests.

### Context limits

| Setting | Value | Where |
|---|---|---|
| Max context accepted by vLLM | 262,144 tokens | `VLLM_MAX_MODEL_LEN` in the profile |
| Context known to OpenCode | 262,144 tokens | `limit.context` in `opencode.json` (`--contexte` at install) |
| Max answer requested by OpenCode | 32,768 tokens | `limit.output` in `opencode.json` |
| Requests processed in parallel by vLLM | 8 | `VLLM_MAX_SEQS` |

The first two values **must be equal** (or OpenCode's smaller). If OpenCode thinks it has more room than vLLM accepts, it does not prune in time and vLLM rejects the request with a "maximum context length" error. The install script sets 65,536 by default (the test PC's value): on the Sparks, pass `--contexte 262144`.

The useful context for the history is therefore about 262,144 − 32,768 ≈ 229,000 tokens. Beyond that, OpenCode reacts in two stages:

1. **Pruning**: old tool results (contents of files read long ago, command outputs) are replaced by a "content erased" mention, keeping the most recent ones intact (on the order of the last 40,000 tokens of results). Requests and answers stay.
2. **Compaction**: when the conversation still approaches the limit, OpenCode asks the model to write a **summary** of it (what was asked, done, decided, the files involved), then restarts from that summary. `/compact` triggers the same by hand.

After a compaction, the agent has lost the detail of the files read: it will reread them if it needs to. This is normal.

**262,144 tokens accepted does not mean 8 sessions of 262,144 tokens at the same time.** vLLM's KV cache is shared among all ongoing requests, and our profile only leaves about 10 to 16 GB per Spark. vLLM announces at startup how many maximum-length requests it can hold ("Maximum concurrency for 262,144 tokens per request" line in its logs). If several developers have long sessions at the same time, vLLM queues requests or interrupts some to resume them later: answers slow down. Short, focused sessions (one task, then `/new`) help everyone. This is one of the points to measure in the [load test plan](../processus/plan-tests-charge.md).

## 5. Settings specific to our installation

All come from [clients/opencode.json](../../clients/opencode.json) (copied to `~/.config/opencode/opencode.json` by `installer-opencode.sh`), from [config/litellm.yaml](../../config/litellm.yaml) and from the active vLLM profile.

| Setting | Value | Effect on the agent |
|---|---|---|
| `provider.local` | `@ai-sdk/openai-compatible`, `baseURL` = `https://spark1.lan/v1` | OpenCode talks to LiteLLM through Caddy like to any OpenAI API |
| `apiKey` | `{env:LITELLM_API_KEY}` | Personal key: each request is attributed to a developer in the LiteLLM log |
| `model` | `local/qwen-local` | The agent loop's model |
| `small_model` | `local/qwen-local` | The model for small tasks (session title, summaries). Same model: these requests also appear in the LiteLLM log |
| `mcp.docs-internes` | `https://spark1.lan/mcp`, team token | Adds the `docs-internes_rechercher_docs` tool to the list sent to the model |
| `tools.docs-internes_*` | list, read, write, execute: disabled | The MCP server can also manipulate files, but these tools are removed: the agent uses its own local tools, subject to permissions |
| `permission.edit` / `permission.bash` | `ask` | Each modification and each command waits for your approval |
| `instructions` | `["AGENTS.md"]` | Project instructions injected at every request |
| `OPENCODE_DISABLE_*` | in `~/.config/ia-locale/env` | No auto-update, no download of the model list or of the LSP servers: nothing goes out to the Internet |
| `--tool-call-parser` | `qwen3_xml` | Translates Qwen's tool calls into OpenAI JSON |
| `--reasoning-parser` | `qwen3` | Separates the `<think>` thinking from the answer |
| `--enable-prefix-caching` | enabled | Avoids recomputing the history at each turn |
| LiteLLM `request_timeout` | 600 s | A request (one turn of the loop) cannot exceed 10 minutes |

On confidentiality: the code read by the agent goes to the Spark (inside the internal network), is processed by vLLM, and is not written anywhere server side. The complete session history, however, is recorded **on the workstation**, in `~/.local/share/opencode/`.

## 6. Seeing what really happens

- **Export a session**: `opencode export` (choose the session) outputs the whole history as JSON, including each tool call and its result. It is the most direct way to see what the model received.
- **OpenCode logs**: `opencode --log-level DEBUG`, or `opencode run --print-logs "…"` to see them in the terminal. The files are in `~/.local/share/opencode/log/`.
- **Server side**: the LiteLLM log (one line per turn: duration, time to first token, input and output tokens) shows how many turns a task took and how the context grew. vLLM's logs give the prefix cache hit rate and the KV cache occupancy.
- **Searches in the standards** are logged by the MCP server (see [GUIDE.md](../../GUIDE.md), section 4).

## Takeaways

- The model **chooses** its context by calling tools; OpenCode **runs** these tools on the workstation and returns the results. There is no code index: the agent explores with `grep`, `glob`, `read`.
- You set the frame (`AGENTS.md`, permissions) and can shorten the exploration with `@file`. This is the most effective lever with a local model.
- Everything goes through `/v1/chat/completions`: files read are text in `tool` messages, the whole history is resent at each turn, vLLM's prefix cache avoids recomputing everything.
- Proper operation rests on three settings to keep consistent: vLLM's **tool parser** (the model's format), the **context length** (vLLM = OpenCode), and the **prefix cache**.
- To measure: number of turns and context size per typical task, prefix cache hit rate, and the real concurrency of long sessions on the duo.

## Links

- [GUIDE.md](../../GUIDE.md), section 4: installing and using OpenCode.
- [Stack overview](vue-ensemble.md).
- [clients/opencode.json](../../clients/opencode.json), [clients/AGENTS.md](../../clients/AGENTS.md), [scripts/installer-opencode.sh](../../scripts/installer-opencode.sh).
- vLLM profile: [config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env](../../config/modeles-spark/qwen3.8-flash-next-nvfp4-duo.env).
- OpenCode documentation: [opencode.ai/docs](https://opencode.ai/docs) (tools, agents, rules, LSP, configuration).
