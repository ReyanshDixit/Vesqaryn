# Role-based inference

The trusted operator chooses endpoints. The [router](../model_router.py) validates each profile before transport. No request is retried or redirected. A missing role uses the selected alias. A misspelled role, unknown alias, disabled vision capability or unauthorized credential binding stops the request.

Example private config.json (merge into the operator store). Replace sample IDs and host before use.

```json
{
  "alias": "local",
  "routes": {"planner": "local", "probe": "hosted", "vision": "eyes"},
  "models": {
    "local": {"base": "http://127.0.0.1:11434/v1", "model": "qwen3:0.6b"},
    "eyes": {"base": "http://127.0.0.1:11434/v1", "model": "my-vision-model", "vision": true},
    "hosted": {"base": "https://provider.example/v1", "model": "my-model", "key_env": "VESQ_API_KEY", "allow_remote": true}
  },
  "credential_endpoints": {"VESQ_API_KEY": "https://provider.example/v1"}
}
```

Planner handles text including browser snapshots. Vision handles PNG-bearing requests. Provider test contacts the probe route, which can differ from the planner. Changing the selected alias leaves explicit routes intact. Remote requests require HTTPS and allow_remote. The NVIDIA_API_KEY variable is reserved for https://integrate.api.nvidia.com/v1. Other key variables require an exact credential_endpoints entry with no trailing slash, including existing custom profiles. Treat config as trusted code. Pins prevent accidental credential misrouting, not malicious configuration changes.

[Routing tests](../tests/test_router.py) check role selection, rejection, credential binding and redacted diagnostics without making remote calls. Actual model quality, cost, endpoint availability and image handling depend on the provider.
