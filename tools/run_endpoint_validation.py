"""Start a temporary loopback server and isolated gateway-backed agent; stop both."""

import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ.copy()
    env["CODE_SANITIZER_API_TOKEN"] = secrets.token_hex(32)
    env["SANITIZER_TEST_URL"] = f"http://127.0.0.1:{port}"
    entry = 'import runpy;runpy.run_module("code_sanitizer.server",run_name="__main__")'
    server = subprocess.Popen(
        [sys.executable, "-I", "-c", entry, "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Server exited before becoming ready")
            try:
                with urlopen(
                    env["SANITIZER_TEST_URL"] + "/health", timeout=1
                ) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Server startup timeout")
        subprocess.run(
            [sys.executable, "-I", str(ROOT / "tools/isolated_endpoint_agent.py")],
            env=env,
            cwd=ROOT,
            check=True,
            timeout=600,
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == "__main__":
    main()
