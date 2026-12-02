"""JSON CLI; no source is overwritten and inference is always explicit."""

import argparse
import json
from pathlib import Path
import sys
from .schemas import Options
from .workflow.runner import sanitize


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deterministic Python preflight")
    parser.add_argument("command", choices=["sanitize", "repair"])
    parser.add_argument("file", help="UTF-8 Python source path, or - for stdin")
    parser.add_argument("--no-format", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=1)
    args = parser.parse_args(argv)
    options = Options(format_code=not args.no_format)
    try:
        if args.file == "-":
            raw = sys.stdin.buffer.read(options.max_bytes + 1)
        else:
            with Path(args.file).open("rb") as stream:
                raw = stream.read(options.max_bytes + 1)
        if len(raw) > options.max_bytes:
            raise ValueError("Source exceeds the byte limit")
        code = raw.decode("utf-8")
        if args.command == "repair":
            from .inference.provider import DeferredClient, repair_client
            from .repair import repair

            report = repair(
                code, DeferredClient(repair_client), args.max_attempts, options
            ).final
        else:
            report = sanitize(code, options)
        print(json.dumps(report.to_dict(), ensure_ascii=True))
        return 0 if report.accepted else 1
    except (OSError, ValueError, RuntimeError, KeyError, IndexError) as exc:
        print(json.dumps({"accepted": False, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
