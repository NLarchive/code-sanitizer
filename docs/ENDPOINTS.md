# REST, MCP and repair providers

| Service | Address | Role |
|---|---|---|
| Sanitizer HTTP server | `http://127.0.0.1:8766` after launch | Deterministic preflight and optional repair |
| Sanitizer MCP | stdio subprocess; no URL | The same service functions exposed as agent tools |
| Local inference gateway (yours, optional) | default `http://127.0.0.1:8000/v1` | OpenAI-compatible model server used by the `local` repair provider |

Importing the package never starts a server. Callers cannot choose a model server in a
request; the provider is fixed by the server's environment.

## Start the HTTP server

```bash
python -m pip install -e ".[server]"
export CODE_SANITIZER_API_TOKEN="$(python -c 'import secrets;print(secrets.token_hex(32))')"
python -m code_sanitizer.server --port 8766
```

PowerShell:

```powershell
python -m pip install -e ".[server]"
$env:CODE_SANITIZER_API_TOKEN = python -c "import secrets;print(secrets.token_hex(32))"
python -m code_sanitizer.server --port 8766
```

The token must be at least 32 ASCII characters without spaces. The server does not print
or store it; use the same value in the client. The launcher binds only `127.0.0.1`, uses
one worker and disables access logs. Stop it with Ctrl+C.

## HTTP routes

| Method and path | Authentication | Behavior |
|---|---|---|
| `GET /health` | None | Server process liveness; does **not** probe the gateway or Ruff |
| `GET /docs` | None | Interactive OpenAPI docs; use **Authorize** with your bearer token |
| `GET /redoc` | None | Read-only schema documentation |
| `GET /openapi.json` | None | Machine-readable endpoint schemas |
| `POST /api/v1/sanitize` | `Authorization: Bearer <token>` | Full deterministic preflight, zero inference |
| `POST /api/v1/repair/stream` | Same | SSE started/result/error events, five-second keep-alives |
| `POST /api/v1/repair` | Same | Preflight first, then at most 0–3 model repair attempts; default 1 |

POST bodies must be UTF-8 `application/json`. Unknown fields are rejected. Maximum
HTTP body is 2 MiB (to allow JSON escapes), with 256 KiB source enforced by the engine.
No file paths, shell commands, gateway URLs or caller-selected tool limits are accepted.

Sanitize request:

```json
{"source_code":"def double(x):\n    return x * 2\n"}
```

The response is the Report, with `accepted`, `code`, `changed`, `diagnostics`,
`transformations`, `steps`, `input_sha256`, `output_sha256`, `inference_calls`,
`duration_ms`, `sandbox_required`, and `schema_version`.

Repair request:

```json
{"source_code":"def double(x)\n    return x * 2\n","max_attempts":1}
```

Repair returns `{"report": <Report>, "model": <model ID or null>, "usage": [...],
"inference_events": [...]}`. If preflight succeeds, `report.inference_calls` is zero and
no model discovery or completion request occurs. Check `report.accepted`; HTTP 200 alone
does not mean the code passed. Model repair does not prove preserved behavior.

```bash
curl -s http://127.0.0.1:8766/api/v1/repair \
  -H "Authorization: Bearer $CODE_SANITIZER_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source_code":"def double(x)\n    return x * 2\n","max_attempts":1}'
```

```powershell
$headers = @{ Authorization = "Bearer $env:CODE_SANITIZER_API_TOKEN" }
$body = @{ source_code = "value=1" } | ConvertTo-Json
$result = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8766/api/v1/sanitize -Headers $headers -ContentType 'application/json' -Body $body
$result.accepted
```

Status codes: 200 completed (inspect `accepted`), 400 invalid host/UTF-8/deep JSON,
401 missing/wrong token, 403 cross-origin request, 408 body read timeout, 413 body
too large, 415 unsupported media/encoding, 422 invalid request fields/JSON,
429 busy (`Retry-After: 4`), 503 tool or inference unavailable (or Uvicorn overload).
At most four requests are admitted in the adapter; only one repair runs at a time.
Excess work is rejected, not queued without a bound. Inference socket timeouts and
cooperative retries can take minutes; use a generous client timeout.

## Streaming clients

`POST /api/v1/repair/stream` accepts the same JSON and bearer token as repair.
It immediately emits `event: started`, then SSE comment keep-alives every five
seconds while bounded repair runs, then `event: result` containing the normal
repair wrapper. Busy/unexpected failures are `event: error` with status 429/503 inside
the data, because HTTP headers have already been sent. Input/auth failures keep normal
HTTP status codes. This streams progress and the final report, not generated tokens.
Disconnected callers do not cancel an already running inference thread; capacity
stays occupied until that bounded operation completes. Clients and proxies should
consume SSE immediately and disable buffering.

```bash
curl -N http://127.0.0.1:8766/api/v1/repair/stream \
  -H "Authorization: Bearer $CODE_SANITIZER_API_TOKEN" \
  -H "Content-Type: application/json" --data-binary @request.json
```

## MCP stdio tools

Tools: `sanitize_python_code(source_code)` and
`repair_python_code(source_code, max_attempts=1)`. Return values match the HTTP
sanitize report and repair wrapper respectively. The agent launches a dedicated
stdio server; no bearer token is needed for its owned pipe. Input is still validated,
but stdio is intended for trusted local launchers, not arbitrary public streams.

```json
{
  "mcpServers": {
    "code-sanitizer": {
      "command": "python",
      "args": ["-m", "code_sanitizer.server.mcp_server"]
    }
  }
}
```

Use the interpreter where the package (with the `mcp` extra) is installed. Multiple MCP
processes have separate locks; the inference gateway remains the cross-process admission
authority.

## Repair providers

### Local OpenAI-compatible gateway (`local`, default)

Any OpenAI-compatible server on a loopback address, for example a llama.cpp server.
Default `http://127.0.0.1:8000/v1`; override with `CODE_SANITIZER_LOCAL_URL` (loopback
only). The served model is discovered unless `CODE_SANITIZER_MODEL_CARD` names one.
Optional process-local pacing: `CODE_SANITIZER_LOCAL_RPM`. Library callers can use
`LocalClient(stream=True, thinking=False)`; thinking is only forwarded when specified,
through `chat_template_kwargs.enable_thinking`. Streams must finish with `[DONE]` and
finish reason `stop`; truncation, malformed JSON, tool calls, refusals and responses over
2 MiB fail closed. The socket timeout is an inactivity timeout (maximum 300 seconds).

### NVIDIA API (`nvidia`)

Put `NVIDIA_API_KEY=...` in the environment or in a gitignored `.env` (template:
`.env.example`), then set `CODE_SANITIZER_INFERENCE_PROVIDER=nvidia`. Use
`CODE_SANITIZER_ENV_FILE` for an explicit file path; an existing environment variable
takes precedence. API callers still use the sanitizer's own bearer token.

Model cards live in `src/inference/nvidia/<card>.json`
(`Mistral-Large-4`, `Mistral-Large-4-Low`); select one with `CODE_SANITIZER_MODEL_CARD`.
The provider JSON holds the default card, endpoint and quota; cards hold the model ID,
output cap and generation parameters.

The profile allows **40 HTTP attempts per rolling minute**; the 41st waits for a slot.
A provider 429 allows one retry, honoring `Retry-After` within a 60-second budget.
Repair results record waits in `inference_events`. Parallel workers coordinate through
a local SQLite file at `~/.code_sanitizer/quota.sqlite3` (`CODE_SANITIZER_QUOTA_DB` to
override; use the same path for every worker). Other hosts still share the upstream
account quota. `CODE_SANITIZER_EXTERNAL_STREAM=1` enables SSE and
`CODE_SANITIZER_EXTERNAL_TIMEOUT` (1–300 s) sets socket timeouts.

### Registering your own adapter

The CLI, REST and MCP repair paths resolve adapters through the packaged
`src/inference/providers.json` (installed as `code_sanitizer/inference/providers.json`). Select a key with
`CODE_SANITIZER_INFERENCE_PROVIDER`, or set `CODE_SANITIZER_PROVIDER_REGISTRY` to an
administrator-managed JSON file:

```json
{
  "default_provider": "example",
  "providers": {"example": "my_package.adapter:create_client"}
}
```

The registry imports Python code, so keep it under deployment control. The factory
receives `card_name` from `CODE_SANITIZER_MODEL_CARD` and returns an object with
`generate(prompt, max_tokens=4096)`; `generate(prompt)` alone is also accepted.
Credentials, endpoint rules, model cards and retry policy belong to the adapter.

## End-to-end endpoint check

With a local gateway running:

```bash
python tools/run_endpoint_validation.py
```

The harness starts an authenticated temporary HTTP server, launches a separate Python
agent under `python -I`, and tears the server down. The agent discovers OpenAPI, generates
code through the gateway, checks deterministic rejection and token-free paths, repairs
through HTTP, then launches an independent MCP stdio process and tests discovery,
sanitization and repair. No model-generated source is executed. Evidence is written to
`docs/evidence/isolated_endpoint_agent.json`. A fresh interpreter is process isolation, not an
OS security sandbox.

Acceptance means syntax and selected lint preflight, not type checking, behavioral
correctness, or safe host execution. This is local development tooling; public deployment
still needs OS quotas, deployment hardening and sustained-load validation.
