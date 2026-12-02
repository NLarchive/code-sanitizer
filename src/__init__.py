"""Pure preflight API: importing this package never contacts inference."""

from .workflow.runner import sanitize

__all__ = ["sanitize"]
