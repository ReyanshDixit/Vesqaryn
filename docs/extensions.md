# Operator extensions

Merge reviewed entries into the operator configuration. Require exact authorization for the resolved action. Treat all returned data as untrusted, potentially private content.

```json
{
  "mcp":{"local":{"url":"http://127.0.0.1:9000/mcp","tools":["echo"]}},
  "skills":{"probe":{"kind":"mcp","args":{"op":"call","server":"local","tool":"echo","arguments":{"message":"hello"}}}}
}
```

Use skill objects {"op":"list"} and {"op":"run","name":"probe"}. MCP accepts {"op":"list","server":"local"} or the configured call above. HTTP JSON responses only, protocol 2025-06-18, first page only. Use HTTPS for remote endpoints and optional token_env. Cancellation occurs between requests. A timeout after dispatch leaves effects unknown. No SSE, session deletion or guaranteed server-side cancellation.

Terminal requires image set to a locally installed trusted Linux image by repository digest and a local Docker Desktop socket. No host shell fallback. Use {"argv":["/bin/pwd"],"env":{},"timeout":30}. Only disposable /work persists within one invocation. Trust Docker daemon, VM, kernel, image and operator. Special device files remain visible. Inspect docker ps -a after interrupted cleanup and remove only confirmed orphan containers.

Before use run python3 -m unittest discover -s tests -p test_extensions.py -v with VESQ_TEST_IMAGE set to the digest reference of an English BusyBox image and VESQ_TEST_MCP set to a trusted echo server URL. Skips block release.

The optional Linux runner uses /var/run/docker.sock. Access to a Docker daemon is highly privileged. Use a dedicated trusted runner. The main branch workflow exercises a versioned BusyBox image resolved to its pulled digest. The separate Ollama check downloads a container and Qwen model to the temporary Linux runner. These are live integration tests, independent of private desktop access.
