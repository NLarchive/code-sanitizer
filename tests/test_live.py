import os
import pytest
from code_sanitizer.inference.local import LocalClient
from code_sanitizer.repair import repair

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        "1"
        not in (
            os.getenv("CODE_SANITIZER_LIVE_TEST"),
            os.getenv("APP_GEN_LIVE_TEST"),  # legacy alias
        ),
        reason="opt-in local inference",
    ),
]


def test_local_repair_and_zero_call_fast_path():
    client = LocalClient()
    clean = repair("```python\ndef double(x):\n    return x * 2\n```", client)
    assert clean.final.accepted and client.requests == 0
    fixed = repair("def double(x)\n    return x * 2\n", client)
    assert fixed.final.accepted, fixed.final.to_dict()
    assert client.requests == 1
    print(
        {
            "model": client.model,
            "usage": client.usage,
            "preflight_ms": clean.final.duration_ms,
            "repaired_code": fixed.final.code,
        }
    )
