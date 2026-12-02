"""10: Record the output digest; the runner emits the serializable report."""

import hashlib


def execute(ctx):
    ctx.output_sha256 = hashlib.sha256(
        ctx.code.encode("utf-8", errors="surrogatepass")
    ).hexdigest()
