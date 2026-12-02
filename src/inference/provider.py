"""Resolve a repair adapter from trusted deployment configuration."""

from importlib import import_module
from importlib.resources import files
import json
import os
from pathlib import Path

from ..errors import ProviderConfigurationError


DEFAULT_MAX_TOKENS = 4096


class DeferredClient:
    """Resolve the adapter only when preflight needs inference."""

    def __init__(self, factory):
        self.factory = factory
        self.client = None

    def generate(self, prompt: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> str:
        if self.client is None:
            try:
                self.client = self.factory()
            except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
                raise ProviderConfigurationError(
                    "Inference provider configuration is invalid or unavailable"
                ) from exc
        if max_tokens == DEFAULT_MAX_TOKENS:
            # Custom providers may implement generate(prompt) only.
            return self.client.generate(prompt)
        return self.client.generate(prompt, max_tokens=max_tokens)


def repair_client():
    override = os.getenv("CODE_SANITIZER_PROVIDER_REGISTRY")
    source = (
        Path(override) if override else files(__package__).joinpath("providers.json")
    )
    registry = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(registry, dict) or not isinstance(
        registry.get("providers"), dict
    ):
        raise ValueError("Provider registry must contain a providers object")
    providers = registry["providers"]
    default = registry.get("default_provider")
    if not isinstance(default, str) or default not in providers:
        raise ValueError(
            "Provider registry default_provider must name a registered provider"
        )
    name = os.getenv("CODE_SANITIZER_INFERENCE_PROVIDER", default)
    if name not in providers:
        raise ValueError(
            f"Unknown inference provider {name!r}. Available: {', '.join(sorted(providers))}"
        )
    target = providers[name]
    if not isinstance(target, str):
        raise ValueError("Provider factory must use module:function format")
    module, sep, attribute = target.partition(":")
    if (
        not sep
        or not all(part.isidentifier() for part in module.split("."))
        or not attribute.isidentifier()
    ):
        raise ValueError("Provider factory must use module:function format")
    try:
        factory = getattr(import_module(module), attribute)
    except (ImportError, AttributeError) as exc:
        raise ValueError(f"Could not load factory for provider {name!r}") from exc
    if not callable(factory):
        raise ValueError(f"Factory for provider {name!r} is not callable")
    client = factory(card_name=os.getenv("CODE_SANITIZER_MODEL_CARD"))
    if not callable(getattr(client, "generate", None)):
        raise ValueError(f"Provider {name!r} must supply a generate method")
    return client
