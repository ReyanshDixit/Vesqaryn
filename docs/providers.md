# Provider configuration

Choose an ID from the [NVIDIA catalog](https://build.nvidia.com/) in place of org/model below. Each preset replaces only its named profile and selects it. Add --vision only on a compatible model when sharing images is appropriate.

```sh
python3 v.py provider local qwen3:0.6b
python3 v.py provider nvidia org/model
python3 v.py provider list
python3 v.py provider use local
```

The list reports credential presence, never validity. A missing key prevents inference. The provider commands make no network request. Existing custom aliases can be selected with provider use. Enabling NVIDIA allows remote requests for that profile.

For manual configuration, use a trusted private config. Set alias to nvidia and add this entry inside models. Choose an available chat model ID from the [NVIDIA catalog](https://build.nvidia.com/). Replace the example ID before use.

```json
{"nvidia":{"base":"https://integrate.api.nvidia.com/v1","model":"org/model","key_env":"NVIDIA_API_KEY","allow_remote":true,"vision":false}}
```

In Bash use the current shell only.

```bash
read -rsp 'NVIDIA API key: ' NVIDIA_API_KEY
export NVIDIA_API_KEY
python3 v.py provider use nvidia
python3 v.py start 'Report host system info with one system info step'
unset NVIDIA_API_KEY
python3 v.py provider use local
```

[API reference](https://docs.nvidia.com/nemo-helix/documentation/reference/troubleshooting/guardrails). HTTPS bearer authentication. Remote requests may incur fees and expose goals, app aliases and any supplied observation to the provider. Enable vision only for a compatible endpoint and user-approved image sharing. Never include credentials in a task, screenshot or repository. No live NVIDIA request was made during development.

[Ollama](https://docs.ollama.com/api/openai-compatibility) at the default loopback URL requests schema-constrained output at temperature zero. Set structured to false for JSON-object mode, or json_mode to false for incompatible servers. The decoder accepts a complete JSON plan with optional leading thinking block and optional JSON fence. It rejects partial, duplicate-key or concatenated plans. Truncation requires a shorter goal or larger token budget. The original JSON error alone cannot identify the offending payload.
