"""Shared exception types, defined once so no layer imports another to raise them."""


class ProviderHTTPError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class ProviderConfigurationError(RuntimeError):
    pass
