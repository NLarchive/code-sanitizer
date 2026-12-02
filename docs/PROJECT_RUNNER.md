# Isolated project runner (optional)

The ten preflight steps never execute code. When you also need to run a small generated
project's tests, `code_sanitizer.project_runner` preflights every file first and then runs
the accepted sources with their `unittest` suite inside a disposable, rootless Podman
container.

```bash
podman pull docker.io/library/python:3.12-slim
python -m code_sanitizer.project_runner path/to/project            # Linux / macOS
python -m code_sanitizer.project_runner path\to\project --wsl-distro Ubuntu-24.04   # Windows via WSL
```

## Input contract

- Up to 32 top-level `*.py` files plus `tests/test_*.py`, 256 KiB in total, UTF-8.
- No symlinks or paths outside the project root.
- Any file that fails preflight stops the run with `status: preflight_failed` and that
  file's report. Nothing is executed in that case.

## Container settings

| Setting | Value |
|---|---|
| Network | `--network=none` |
| Host files | none mounted; sources are sent on stdin and written to a 4 MiB `noexec` tmpfs |
| Filesystem | `--read-only`, file size limit 256 KiB |
| User and privileges | `--user=65534:65534`, `--cap-drop=ALL`, `no-new-privileges` |
| Resources | 128 MiB memory, no swap, 16 processes, 1 CPU |
| Time | `--timeout` 1–60 s (default 20); the container is removed on timeout |
| Image | `docker.io/library/python:3.12-slim`, `--pull=never` (pull it yourself first) |
| Output | at most 64 KiB returned; longer output is marked truncated |

Result: `{"status": "passed" | "failed" | "timeout" | "preflight_failed", ...}`.

## Verified behaviour

On rootless Podman (Ubuntu 24.04 under WSL) a test workload ran as UID 65534, could not
see the host workspace or a host credential, had no outbound network, and reported
128 MiB memory, no swap, 16 processes and one CPU. An overdue workload was stopped and its
container removed.

## Known limitation

The test suite and the generated module run in the **same Python process** inside the
container. Generated code can therefore influence its own test results (for example by
patching `unittest`). Treat a pass as a development signal, not adversarial release
evidence. An out-of-process test oracle is planned.
