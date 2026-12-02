"""Loopback-only launcher: python -m code_sanitizer.server --port 8766."""

import argparse
import uvicorn
from .app import create_app


def main():
    parser = argparse.ArgumentParser(description="Local sanitizer HTTP server")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    uvicorn.run(
        create_app(),
        host="127.0.0.1",
        port=args.port,
        workers=1,
        access_log=False,
        timeout_keep_alive=5,
        limit_concurrency=16,
    )


if __name__ == "__main__":
    main()
