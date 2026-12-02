# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
[private vulnerability reporting](https://github.com/NLarchive/code-sanitizer/security/advisories/new)
rather than a public issue. Include a minimal input that reproduces the problem and the
report or traceback you observed. We aim to acknowledge reports within five working days.

## Threat model in one paragraph

code-sanitizer treats submitted source and model output as untrusted text. The ten
preflight steps parse, compile (without executing), lint and format it in bounded
subprocesses; they never import or run it. **Preflight is not a sandbox.** `accepted: true`
does not mean the code is safe to execute. The REST server binds to loopback only and
requires a bearer token; it is not hardened for direct internet exposure (no OS memory,
disk or CPU quotas). The optional project runner executes tests in a locked-down Podman
container, but tests and generated code share one process inside it.

In scope: escapes from the input bounds, code execution during preflight, authentication
or origin-check bypasses in the REST adapter, secrets written to reports or logs, and
repairs accepted despite failing a check. Out of scope: behaviour of code you choose to run
outside the project runner, and limits of the upstream model provider.

## Secrets

Never commit `.env`. The NVIDIA adapter reads `NVIDIA_API_KEY` from the environment or a
gitignored `.env`; reports record model IDs and token usage, not keys.
