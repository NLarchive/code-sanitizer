from code_sanitizer.repair import repair
from code_sanitizer.schemas import Options


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = 0

    def generate(self, prompt, max_tokens=4096):
        self.calls += 1
        assert "diagnostics" in prompt
        return self.response


def test_normalizable_code_spends_no_tokens():
    client = FakeClient("unused")
    result = repair("```python\nx=1\n```", client)
    assert result.final.accepted
    assert result.inference_calls == client.calls == 0


def test_invalid_code_repaired_and_revalidated():
    client = FakeClient("def double(x):\n    return x * 2\n")
    result = repair("def double(x)\n    return x * 2\n", client)
    assert not result.initial.accepted and result.final.accepted
    assert result.inference_calls == client.calls == 1


def test_failed_repair_never_reported_as_success():
    client = FakeClient("still invalid Python")
    result = repair("if invalid", client, max_attempts=2)
    assert not result.final.accepted
    assert client.calls == 2


def test_size_failure_never_sent_to_inference():
    client = FakeClient("unused")
    result = repair("a" * 100, client, options=Options(max_bytes=50))
    assert not result.final.accepted and client.calls == 0
