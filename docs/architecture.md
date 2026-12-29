# Authority and data flow

```mermaid
flowchart TD
    Voice[On-device speech draft] --> Review[Human review]
    Review --> CLI[Operator CLI]
    CLI -->|Goal and consented observations| Model[Configured planner]
    Model -->|Untrusted JSON| Schema[Schema and DAG validation]
    CLI -->|Explicit plan| Schema
    Schema --> Journal[(Private SQLite)]
    CLI -->|Approval or correction| Journal
    Journal --> Owner[Single dispatcher]
    Owner -->|Private socket| Child[One-shot target service]
    Child --> Desktop[Swift Aqua helper]
    Child --> Browser[Dedicated Chromium CDP]
    Child --> Docker[Disposable Linux container]
    Child --> MCP[Allowlisted MCP server]
    Child -->|Untrusted result| Journal
    Owner -->|Host info or create-only note| Journal
```

The portable operator avoids a VM boot for every read and reaches the active Aqua session. A Linux VM alone cannot observe that session. Python is trusted host code. Only the optional command runs in a Docker Linux VM. No general agent VM, kernel-level operator confinement or proof of Landlock equivalence. An isolated VM reduces exposure to a compromised interpreter at the cost of guest RAM, provisioning and a separate authenticated Mac bridge. Neither architecture has a measured head-to-head result.

```mermaid
flowchart LR
    Untrusted[Model or page] -->|Data only| Policy[Operator validation]
    Policy -->|Reviewed request| Target[Local target process]
    Target -->|OS permissions| Aqua[Mac session]
    Target -->|No host mounts| Guest[Docker guest]
```

The dispatcher writes operation IDs before work. A store-wide advisory file lock covers execution. SQLite BEGIN IMMEDIATE transactions serialize control changes. Independent system, note, health and skill-list reads share a bounded thread pool. Other work runs alone. Separate homes and manual input bypass this lock. One owner per machine is required. An observation ID joins each result to an operation and plan revision. Events omit goals and result bodies. The private database includes them in plaintext. Use a dedicated account, encrypted disk and synthetic inputs. Never supply credentials through tasks. Provider keys come from environment variables. Logs and artifacts have different sensitivity.

POSIX uses a private Unix socket pair and a separate pipe with a one-time ticket. Windows uses one private inherited pipe for the ticket and request, with a separate response pipe. On Windows access depends on the inherited handles, not an independent ticket channel. No listening port. Version 1 accepts one step and scoped configuration, bounded to 4 MiB with a 16 MiB response ceiling. The target revalidates the operation. This protects the interface against accidental cross-wiring, not hostile processes running as the same user. Helpers share the host identity. Raw helper invocation bypasses the journal. A privileged Docker daemon, CDP endpoint, MCP server and configured binaries must all be trusted.

After a crash run the same task again to quarantine an active dispatch. Inspect the target independently. Unknown effects can only be abandoned, followed by an explicit replacement plan. A review result can be confirmed manually. An approval binds revision, action, configuration and nonce. Config changes invalidate it. Runtime identity behind a URL can still change. Pause and cancellation are cooperative. An action already sent may complete. Never use these adapters for purchases, account changes, sharing, submissions or communications. Process termination cannot recall remote work.
