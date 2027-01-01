# Vesqaryn

[Build and open Vesqaryn Live on macOS](docs/live.md) · Opt-in speech, focused-window OCR, dedicated browser tabs and one approval per action.

A local-first computer agent targeting macOS, Linux and Windows. Launch a configured app, inspect a browser tab or review a model's next desktop action. Run explicit plans offline or select your own OpenAI-compatible model.

**Engineering preview · Production NO-GO** · [Test record](docs/rebuild-checks.txt) · [Feature matrix](docs/matrix.md) · [Design](docs/architecture.md) · [Engineering mandate](MASTER_PROMPT.md)

Vesqaryn is independent of NVIDIA. [NVIDIA NOCA v0.0.2](docs/reference.md) is the pinned engineering reference. The local suite exercises the task lifecycle, provider decoding, permissions policy and context binding. Hosted Linux tests passed with real Qwen inference, Chromium and disposable Docker commands. These checks cover narrow tasks. Personal accounts, live desktop input, NVIDIA requests and speech remain unqualified.

## Quick start and verification

Use a trusted checkout with Python 3.14, Node 24, Git 2.28+ and a C11 compiler. The following exercise creates its own repository, reproduces a failing sum, repairs it on a feature branch and prints a diff and test receipt. It removes both worktrees. It uses no model, GitHub account or microphone.

```sh
git clone https://github.com/ReyanshDixit/Vesqaryn.git
cd Vesqaryn
shasum -a 256 -c SHA256SUMS
python3 v.py repo demo
sh check.sh
```

For pre-merge testing, check out the reviewed integration branch before running the commands. On macOS 14+ with the Swift SDK, run `sh native/build.sh && open native/Vesqaryn.app`. Follow [permission onboarding](docs/live.md). Use typed input to keep the microphone off. In System Settings → Privacy & Security grant only the requested access to the trusted launcher. Revoke in the same pane. Stop and relaunch to recheck. No Full Disk Access or administrator setup is required.

| Path | Evidence and limit |
|---|---|
| MCP | [Loopback integration](tests/test_mcp_transport.py) covers JSON, single-event SSE, scoped TLS bearer, cancellation and journal review. Docker stdio launch and external OAuth remain unqualified. |
| Workspace | [POSIX integration](tests/test_workspace_io.py) verifies named read and create grants. Windows file access is blocked. |
| Repository | [Real Git exercise](tests/test_repo_review.py) uses generated C only. GitHub reads use fixture responses in tests. Publishing, merging and account changes stay manual. |
| Desktop and voice | [Local qualification](docs/extensions.md#local-qualification) requires real hardware. Neither cross-compilation nor synthetic frames establish live control. |
| Browser and model | [Browser tests](tests/browser.test.mjs) use a dedicated profile. [Model task](tests/test_channel.py) needs a separately authorized endpoint. |

```mermaid
flowchart TD
    A[Reviewed goal or named skill] --> B[Validate plan and scope]
    B --> C[Journal exact approval and intent]
    C --> D[Exclusive authenticated controller]
    D --> E[MCP or approved file]
    D --> F[Browser or desktop]
    E --> G[Receipt and operator review]
    F --> G
    G --> H[Confirm or reconcile]
```

Use [connector configuration and troubleshooting](docs/extensions.md) for named tools, file grants and repository inspection. Prefer the direct tool when available. A tool description or web page cannot authorize a second action. The Git exercise and metadata reader are separate explicit CLI commands.

For an existing local OpenAI-compatible server, set `alias` to `local` and `models.local` to `{"base":"http://127.0.0.1:8080/v1","model":"your-served-id"}` in the private config. No model manager is required. For NVIDIA select an available ID with `python3 v.py provider nvidia MODEL_ID` and supply NVIDIA_API_KEY through a secret manager. Hosted inference may cost credits. [Custom provider and credential binding](docs/providers.md).


## Inspect a workflow

[Architecture and NOCA comparison](docs/rebuild.md) · [Role routing](docs/routing.md) · [Named stores](docs/sandboxes.md) · [Controller contracts](docs/contracts.md)

Run this once from the checkout with Python 3.14. It uses a new local task store, reads host information and displays the evidence. No model, desktop permission or paid service is required.

```sh
python3 v.py routes
python3 v.py sandbox create lab
python3 v.py --sandbox lab execute info
python3 v.py --sandbox lab tui --once
```

On subsequent runs skip creation. Replace --once with an interactive session by omitting that flag. Named stores separate journals and notes. They share the same physical desktop. A disabled vision route is expected with a text-only model. Existing custom API keys require an explicit endpoint binding in config.json.

## Get a result immediately

Run `python3 v.py execute info` for a local system report. No model is contacted. Selecting a provider and listing profiles only read or update settings. A present key may be invalid. Run `python3 v.py provider test` to send a short text request with no screen, goal or application data. A connected response confirms a text completion only. Hosted calls may cost credits.

Use `python3 v.py execute "Use one system info step to report the host OS"` to ask the active model for a plan and run it. The same approval and review gates apply. Use start instead to save a plan for inspection before running. Neither command automatically launches the desktop UI.

## Pick a workflow

|Goal|Start here|
|---|---|
|Run immediately without a model|[Offline plan](#run-the-offline-path)|
|Choose Ollama, NVIDIA or another endpoint|[Provider setup](docs/providers.md)|
|Observe, act and recheck a target|[Supervised desktop and browser guide](docs/agent.md)|
|Compare actual platform support|[Platform requirements](docs/platforms.md) and [acceptance matrix](docs/matrix.md)|

The Intel and arm64 macOS binaries both compile. Linux X11 and Windows are experimental adapter targets. No universal desktop compatibility claim. [Review the source comparison](docs/reference.md).

## Run the offline path

Use Python 3.14.7. No pip packages, API key, network service or paid account required. Run from a trusted checkout.

```sh
git clone https://github.com/ReyanshDixit/Vesqaryn.git
cd Vesqaryn
export VESQ_HOME="$(mktemp -d)"
python3 v.py doctor
python3 v.py lite system '{"op":"info"}'
python3 v.py start @examples/plan.json
```

Keep that terminal open. Copy the last task ID into TASK. The example inspects this host, creates the local note first with body quiet river, then reads it back. Existing notes cannot be overwritten.

```sh
TASK=replace_with_id
python3 v.py run "$TASK"
# Review the requested action and target. Copy the displayed challenge only if correct.
python3 v.py approve "$TASK" replace_with_challenge
python3 v.py run "$TASK"
python3 v.py events "$TASK"
python3 v.py result "$TASK"
```

Expected result is completed with three verified steps. Run again to inspect the same completion. A new task creating the same note fails. The temporary directory is disposable. Omit VESQ_HOME for durable storage under ~/.vesqaryn. Use one home across all terminals and the voice app.

## Use your own AI

Use a local OpenAI-compatible chat completions server. For example, with [Ollama](https://ollama.com/download/mac) installed on a supported Mac, start the service if needed and pull a small model. Check its license before use.

```sh
ollama serve
# In another terminal in the checkout
ollama pull qwen3:0.6b
python3 v.py start 'Report host system info with only one system info step'
```

The model proposes a DAG. Inspect it with result before run. Invalid JSON, unsupported actions and unavailable endpoints fail. Small models can fail even simple instructions. The start command sends the instruction, app aliases and schema. The agent command supports repeated observations with separate confirmation before each provider request. See [selected window setup](docs/perception/README.md). PNG sharing requires --app, --screen, a vision-enabled route and separate consent. The exact instruction "Report my system information" now uses a deterministic local plan. Use run TASK to execute that plan.

For NVIDIA, select a catalog model and load the key through your shell. This example uses zsh on macOS.

```zsh
read -rs 'NVIDIA_API_KEY?NVIDIA API key: '
export NVIDIA_API_KEY
python3 v.py provider nvidia nvidia/nemotron-3-ultra-550b-a55b
python3 v.py provider test
python3 v.py execute 'Use a single system info step to report my host OS'
unset NVIDIA_API_KEY
python3 v.py provider use local
```

HTTP 410 means the endpoint is gone. The [Nano endpoint](https://build.nvidia.com/nvidia/nemotron-3-nano-30b-a3b) was deprecated. Check the [Ultra API example](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b) for current availability. Run the selection and test commands again. Verify the probe and planner aliases with `python3 v.py routes` if you use role overrides. Choose an available model from [NVIDIA](https://build.nvidia.com/). The example is for text planning. No credential is needed for the offline path. The agent does not provide third-party credits.

For a fresh store only, copy [config.json](examples/config.json) into the private store as config.json after doctor initializes it. Edit alias and the matching base and model. Use a base ending in /v1 for servers exposing /v1/chat/completions. For hosted inference replace the example domain, explicitly enable allow_remote and set the named environment variable outside the repository. Only HTTPS accepts keys. The config example denies terminal and MCP, including nested skills. Never inline secrets. Inspect with python3 v.py config.

MIT licensed. No subscription, credit meter, daily cap or application quota. Each plan has operator-configured safety budgets for steps, workers, elapsed seconds and requested completion tokens. One planning request per natural language start or replan. No automatic retries. Providers may ignore token parameters, limit access, retain prompts or charge. Local inference consumes CPU, RAM, disk, bandwidth for model downloads and electricity. Docker Desktop licensing may depend on organization. No GPU is needed for the offline plan.

## Operator guide

Use python3 v.py --help and put --json before the command for compact output. Human output is indented JSON. list and tui show the queue. status TASK returns the pending request. events and logs show metadata. result includes private evidence. pause and stop address the task ID. resume returns a paused task to ready. Invoke run again after approval, resume, response or resolution. There is no background scheduler.

- respond TASK TEXT records a question answer. It does not rewrite downstream steps. Use replan TASK @file.json or a new instruction to change actions.
- resolve TASK confirmed requires manual inspection of a review result. Confirm only observed outcomes. For uncertain work, inspect independently and use resolve TASK abandon before explicitly replanning. Never rerun an uncertain submission.
- lite KIND JSON creates a one-step task with the same approval policy. Try lite desktop '{"op":"health"}' after building. Use [desktop and voice](native/README.md), [CDP](docs/browser.md) and [skills, terminal and MCP](docs/extensions.md) only on disposable targets. Browser and desktop mutations require disposable_target set to true in config. Direct helper calls bypass operator safeguards.
- [Build, test, troubleshoot and remove](docs/operations.md). A green contract CI run does not authorize a release.
