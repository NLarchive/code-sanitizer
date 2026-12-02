"""Ports: the interfaces the core and workflows depend on; adapters implement them."""

from typing import Protocol


class Generator(Protocol):
    def generate(self, prompt: str, max_tokens: int = 4096) -> str: ...
