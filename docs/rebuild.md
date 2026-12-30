# Vesqaryn architecture review

The [GitDiagram view](https://gitdiagram.com/nvidia/noca) groups 23 components into operator, CLI, sandbox, inference, orchestration and controller responsibilities. This map checks those responsibilities against [NVIDIA NOCA at 647b9ba](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674). The diagram can change independently of the source. Earlier release comparisons remain in [reference.md](reference.md).

## Follow one request

```mermaid
flowchart TD
    Operator --> CLI[v.py]
    CLI --> Console[Queue and step view]
    CLI --> Stores[Named task stores]
    CLI --> Planner[Plan validation]
    Planner --> Router[Planner or vision route]
    Router --> Model[Approved endpoint]
    Planner --> Journal[(SQLite journal)]
    Stores --> Journal
    Console --> Journal
    Journal --> Scheduler[Orchestrator]
    Scheduler --> Review{Approval required?}
    Review -->|Yes| Operator
    Review -->|No or approved| Batch[Bounded executor]
    Batch --> Local[Host info and notes]
    Batch --> RPC[Private controller channel]
    RPC --> Browser[Chromium CDP]
    RPC --> Desktop[Native desktop adapter]
    RPC --> Shell[Docker terminal]
    RPC --> Tools[Skills and MCP]
    Batch --> Assessment[Evidence checks]
    Assessment --> Journal
```

The journal records dispatch IDs before workers start. Each controller receives just its target settings. The parent checks the response version, operation ID and result type. A success from an external controller remains in review until independently verified. Completion requires evidence for every finished step in the active revision. An operator answer counts only for its question. The interactive pilot has its own manual post-action review and optional exact browser text check.

## Feature map

|GitDiagram items and pinned upstream source|Vesqaryn implementation|Acceptance and gap|
|---|---|---|
|Operator, [CLI commands](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/cmd), [terminal runtime](https://github.com/NVIDIA/NOCA/blob/647b9baf596c96cd6eae829515d32f01ec547674/internal/tui/state/runtime.go), [app router](https://github.com/NVIDIA/NOCA/blob/647b9baf596c96cd6eae829515d32f01ec547674/internal/tui/app/app.go), sandbox views|[CLI](../v.py), [console](../console_ui.py)|[Integration test](../tests/test_architecture.py) checks a named queue and evidence display. Live keys need a real terminal. No VM view.|
|[VM manager](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/internal/vm), remote installer, [sandbox store](https://github.com/NVIDIA/NOCA/blob/647b9baf596c96cd6eae829515d32f01ec547674/internal/sandbox/store.go), [managed gateway](https://github.com/NVIDIA/NOCA/blob/647b9baf596c96cd6eae829515d32f01ec547674/internal/managedgateway/gateway.go)|[Named stores](sandboxes.md), shared target lock and private one-shot controller process|[Lifecycle tests](../tests/test_sandboxes.py) check archive guards and traversal. State separation only. VM creation, guest provisioning, remote service installation and managed gateway are unsupported.|
|[Router](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/internal/router), [MCP host and relay](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/internal/mcphost), model clients and agent config|[Role router](routing.md), [profiles](../profiles.py), [MCP client](extensions.md)|[Tests](../tests/test_router.py) check endpoint binding, redacted diagnostics and no silent fallback. No MCP relay, live NVIDIA qualification or central inference daemon.|
|[Agent, orchestrator and tool executor](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/agent/src/noca_agent)|[Orchestration](../orchestrator.py), [execution](../executor.py), [assessment](../assessment.py), [pilot](../pilot.py)|[Crash and dependency tests](../tests/test_journal.py) require no replay. No general autonomous visual assessor.|
|[Computer core, input controller, platform adapters, contract adapters and contracts](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/controllers/computer_controller)|[Contracts](contracts.md), [target](../target.py), [platforms](platforms.md)|[Tests](../tests/test_contracts.py) reject mismatched replies and model credentials in MCP. No remote HTTPS computer service or live desktop certification.|
|[Terminal and browser controllers](https://github.com/NVIDIA/NOCA/tree/647b9baf596c96cd6eae829515d32f01ec547674/controllers)|[Disposable terminal](../extensions.py), [CDP](browser.md)|Run the dedicated [Chrome](../tests/browser.test.mjs) and [Docker](../tests/test_extensions.py) jobs. No persistent shell, managed downloads or Safari.|

## Operator runbook

Use one VESQ_HOME for all named stores on a target machine. Different homes and separate raw helper processes do not share this lock. Start the UI with python3 v.py --sandbox lab tui. Use j and k to select, p to pause, r to return to ready, x then y to stop and q to exit. Use run TASK to dispatch ready work. Use tui --once for a non-interactive snapshot.

After an interruption run python3 v.py --sandbox lab recover. An active owner blocks recovery. An orphan is quarantined with its operation IDs. Use inspect TASK to correlate steps to observed evidence without printing prompts, tool arguments or response bodies. Inspect the actual target before using resolve TASK abandon and explicitly planning any remaining work. Stop cannot dismiss unresolved effects. Archive keeps records in place and blocks future task writes.

The default store stays at the existing path with the same schema. Existing custom authenticated profiles must add [credential endpoint bindings](routing.md). Older clients cannot safely manage new named stores. Back up the complete private home before switching versions. See [local run](rebuild-checks.txt) for environment and skipped tests. Hosted checks and the [release gate](matrix.md) remain separate.
