"""01: Reject oversized, empty, or non-UTF-8 text before invoking any tools."""

import hashlib
from ..schemas import Diagnostic


def execute(ctx):
    if not isinstance(ctx.original, str):
        ctx.reject(Diagnostic("input", "TYPE", "code must be a string"))
        return
    ctx.code = ctx.original
    if len(ctx.code) > ctx.options.max_bytes:
        ctx.code = ""  # Do not encode/hash/echo an oversized Python API input.
        ctx.reject(Diagnostic("input", "SIZE", "Source exceeds the byte limit"))
        return
    try:
        data = ctx.code.encode("utf-8")
    except UnicodeError:
        ctx.reject(Diagnostic("input", "ENCODING", "Source must be valid UTF-8"))
        return
    ctx.input_sha256 = hashlib.sha256(data).hexdigest()
    if len(data) > ctx.options.max_bytes:
        ctx.code = ""
    if len(data) > ctx.options.max_bytes or not ctx.code.strip():
        ctx.reject(
            Diagnostic("input", "SIZE", "Source is empty or exceeds the byte limit")
        )
