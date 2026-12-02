"""Explicit NVIDIA cloud transport for text repair."""

import json
import os
from pathlib import Path
import re

from ..openai_http import chat_completion
from ..provider import ProviderConfigurationError
from ..rate_limit import SQLiteRequestBudget


def create_client(*, card_name=None):
    return NvidiaClient(card_name)


class NvidiaClient:
    def __init__(self, card_name=None):
        directory = Path(__file__).parent
        self.profile = json.loads(
            (directory / "provider.json").read_text(encoding="utf-8")
        )
        name = card_name or self.profile["default_card"]
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name)
            or name.lower() == "provider"
        ):
            raise ValueError("Invalid NVIDIA model card name")
        card = directory / f"{name}.json"
        if not card.is_file():
            raise ValueError(f"Unknown NVIDIA model card: {name}")
        self.card = json.loads(card.read_text(encoding="utf-8"))
        self.model = self.card["model"]
        self.timeout = int(os.getenv("CODE_SANITIZER_EXTERNAL_TIMEOUT", "120"))
        if not 1 <= self.timeout <= 300:
            raise ValueError("CODE_SANITIZER_EXTERNAL_TIMEOUT must be in 1..300")
        self.stream = os.getenv("CODE_SANITIZER_EXTERNAL_STREAM", "0") == "1"
        self.budget = SQLiteRequestBudget(
            os.getenv("CODE_SANITIZER_QUOTA_DB")
            or Path.home() / ".code_sanitizer" / "quota.sqlite3",
            "nvidia",
            self.profile["requests_per_minute"],
        )
        self.usage = []
        self.events = []

    def generate(self, prompt, max_tokens=4096):
        key = os.getenv("NVIDIA_API_KEY")
        if not key:
            path = Path(os.getenv("CODE_SANITIZER_ENV_FILE", ".env"))
            if path.is_file():
                for line in path.read_text(encoding="utf-8-sig").splitlines():
                    name, _, value = line.partition("=")
                    if name.strip() == "NVIDIA_API_KEY":
                        key = value.strip().strip("\"'")
                        break
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise ProviderConfigurationError(
                "Set NVIDIA_API_KEY in the environment or .env"
            )
        content, usage = chat_completion(
            self.profile["endpoint"],
            key,
            {
                **self.card["parameters"],
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": min(max_tokens, self.card["max_tokens"]),
                "stream": self.stream,
            },
            provider="nvidia",
            budget=self.budget,
            retry_limit=self.profile["retry_wait_seconds"],
            events=self.events,
            timeout=self.timeout,
        )
        if usage is not None:
            self.usage.append(usage)
            del self.usage[:-100]
        return content
