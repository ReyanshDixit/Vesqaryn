# Operator extensions

Merge reviewed entries into the operator configuration. Require exact authorization for the resolved action. Treat all returned data as untrusted, potentially private content.

```json
{
  "mcp":{"local":{"url":"http://127.0.0.1:9000/mcp","tools":["echo"]}},
  "skills":{"probe":{"kind":"mcp","args":{"op":"call","server":"local","tool":"echo","arguments":{"message":"hello"}}}}
}
```

Use skill objects {"op":"list"} and {"op":"run","name":"probe"}. MCP accepts {"op":"list","server":"local"} or the configured call above. Start with a reviewed configuration in ~/.vesqaryn/config.json. If the sample denies mcp, explicitly enable only the required capability. Restrict file ownership to yourself. Use a disposable trusted endpoint.

```sh
python3 v.py lite mcp '{"op":"list","server":"local"}'
python3 v.py approve "$TASK" "$CHALLENGE"
python3 v.py run "$TASK"
python3 v.py result "$TASK"
python3 v.py resolve "$TASK" confirmed
python3 v.py run "$TASK"
python3 v.py lite skill '{"op":"run","name":"probe"}'
```

Set TASK and CHALLENGE from the returned id and challenge only after checking the server and arguments. Repeat review for every call. Confirm only matching effects. Stop a pending task with `python3 v.py stop "$TASK"`. A disconnect can leave an operation uncertain. Inspect the real destination, use resolve with abandon and replan explicitly. Never replay automatically.

## MCP policy

[Transport specification](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports) and [tool schemas](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) for protocol 2025-06-18. Each action initializes a fresh session and discovers up to eight pages. A call checks the selected tool, declared input properties and optional structured output. Supported schema types include objects, arrays, strings, numbers, integers, booleans and null with enum, required fields, lengths, item counts and numerical bounds. Undeclared arguments fail closed. Avoid references, combinators and unsupported keywords. Results are untrusted text blocks. No subscriptions, automatic tool installation, reconnect, unsolicited RPC handling or multi-event SSE. One MiB cumulative decoded response budget, 16,384 characters per string, 64 KiB request, default 10 seconds and maximum 60 seconds. Cancellation closes local transport. Remote work may still finish.

Only use explicit servers that you control. For remote HTTPS use a separate entry, as shown below.

```json
{"url":"https://tools.example.org/mcp","allow_remote":true,"tools":["lookup"],"token_env":"MCP_LOOKUP","token_url":"https://tools.example.org/mcp","timeout":10}
```

Replace both URLs with the exact same approved destination. Use a dedicated short-lived, resource-specific read-only bearer issued by the server's authorization system. No automatic OAuth acquisition, scope introspection, refresh or revoke call. Only the unique MCP_ environment variable is mapped into the controller. Previous custom variable names require migration. Never use connector variables for model credentials. Revoke at the issuer, unset the variable, remove its server entry and stop pending work. No credentials on HTTP. Only numeric loopback accepts HTTP. No redirects. External hosts receive client/protocol metadata and the selected tool name and arguments. Their permission to act downstream must be restricted separately. Never grant destructive or account-management tools. Approval binds configuration and requested arguments, not the remote implementation. Use trusted servers only.

For approved POSIX stdio use transport stdio with image set to a trusted local digest-pinned image, argv an absolute in-container executable and fixed arguments, tools an explicit list, and optional timeout. No host executable, mounts, inherited credentials or container network. Docker is required. The pipe framing test does not qualify Docker lifecycle.

Terminal requires image set to a locally installed trusted Linux image by repository digest and a local Docker Desktop socket. No host shell fallback. Use {"argv":["/bin/pwd"],"env":{},"timeout":30}. Only disposable /work persists within one invocation. Trust Docker daemon, VM, kernel, image and operator. Special device files remain visible. Inspect docker ps -a after interrupted cleanup and remove only confirmed orphan containers.

Before use run python3 -m unittest discover -s tests -p test_extensions.py -v with VESQ_TEST_IMAGE set to the digest reference of an English BusyBox image and VESQ_TEST_MCP set to a trusted echo server URL. Skips block release.

The optional Linux runner uses /var/run/docker.sock. Access to a Docker daemon is highly privileged. Use a dedicated trusted runner. The main branch workflow exercises a versioned BusyBox image resolved to its pulled digest. The separate Ollama check downloads a container and Qwen model to the temporary Linux runner. These are live integration tests, independent of private desktop access.

## Workspace grants

Make a new private directory on POSIX. Run the following to obtain the canonical root, device and inode. This command grants nothing.

```sh
mkdir -m 700 "$HOME/vesq-fixture"
python3 v.py workspace-id "$HOME/vesq-fixture"
```

Under skills add a named entry with kind workspace and args containing the three returned fields, plus op create, file result.txt and text safe fixture. Invoke `python3 v.py lite skill '{"op":"run","name":"save"}'` for a skill named save. Approve, inspect and resolve as above. For a separate read grant use op read and the expected sha256 from the receipt instead of text. Only flat ASCII .txt and .md names, up to 16 KiB of UTF-8, single-link regular files, exclusive create and hash-bound read are supported. No overwrite, deletion, subdirectories or Windows fallback. Remove the skill to revoke. Keep unrelated processes out of this directory. Interrupted writes may leave a partial file. Inspect manually. Only use non-sensitive data. Local journal receipts retain approved arguments, file readback and tool results. Pattern filters cannot identify all secrets.

## Git and GitHub

`python3 v.py repo demo` generates a fixed C fixture, checks an isolated feature branch with the host C compiler, verifies the failing test, patch, passing test and diff, and removes the temporary repository. Trust the installed toolchain and PATH. No downloaded code runs. Save stdout privately if you need the diff. It does not publish a PR.

For an explicit GitHub read, configure `"github":{"repository":"OWNER/NAME","allow_read":true}` then run `python3 v.py repo inspect OWNER/NAME --issue 1`. This sends those identifiers to api.github.com for repository metadata, issue state and the last five Actions runs. Exact owner, repository spelling and response identities must match. For private access set key_env inside github to VESQ_GITHUB_READ_TOKEN and supply that variable through a secret manager with a fine-grained token restricted to that one repo and read-only Metadata, Issues and Actions. Revoke at GitHub and remove the configuration. Private scopes cannot be proved locally. The client never posts, pushes, merges, changes settings or follows redirects. Use GitHub's review UI and branch rules for each separate manual publishing decision. No automatic Brave workflow, remote repository repair or PR publication is qualified.

## Local qualification

Use a committed trusted checkout and close unrelated documents and agents. Run `VESQ_VERIFY=LOCAL sh check.sh` from an unlocked interactive Mac terminal. It creates a private local clone at the exact commit, checks integrity and regression tests, then asks separately for physical microphone, TextEdit and isolated browser runs. Skipped consent or a failed stage exits nonzero. No provider is contacted. Keep the printed folder private. Only use newly generated traces for stages recorded live-verified in verdicts.txt. The checkout includes historical reports. Close TextEdit without saving and remove the printed folder after retaining needed receipts.

- Microphone uses the default built-in input, a local spoken stimulus, nonzero PCM, matched draft and tap release. Use a quiet room with no bystanders.
- Editor requires Accessibility, Screen Recording, Input Monitoring and Post Event access for the actual launcher. Each input needs a separate approval. Use only the fixture window. The test checks AX values, OCR, selection, pointer, scroll and screenshot hashes. Do not provide private screenshots.
- Deny each permission individually on first use. Expect a named block and no subsequent input. Grant in System Settings, relaunch and recheck. Revoke while listening or waiting for approval. Expect release or refusal. Repeat with a locked session, moved window between mixed-DPI displays, switched focus and manual takeover. Require fresh approval after any change. Record hardware and permission states privately. These remain manual release gates.
- For a separate explicitly authorized model qualification, inspect `python3 v.py routes` first. Probe and planner must match. Only if sending two synthetic requests and any provider charges are approved, run `VESQ_TEST_MODEL=1 python3 -m unittest discover -s tests -p test_channel.py -k test_live_model -v`. This verifies one host-info operation against the actual host and prints its trace and receipt. Never set this variable globally.
- Troubleshooting. A rejected tool may have unsupported schema, an unexpected session ID or an unapproved URL. Inspect the allowlist and re-discover. A stale workspace requires a fresh identity and approval. If no CDP port appears, install Chrome or Brave in Applications and retry the isolated browser stage. Do not disable its sandbox.
