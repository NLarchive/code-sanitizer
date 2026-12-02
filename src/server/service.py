"""Single implementation shared by REST and MCP; no unbounded inference queue."""

from threading import BoundedSemaphore
from ..inference.provider import DeferredClient, repair_client
from ..repair import repair
from ..workflow.runner import sanitize


class BusyError(RuntimeError):
    pass


class Service:
    def __init__(self, client_factory=None):
        self.client_factory = client_factory or repair_client
        self.capacity = BoundedSemaphore(4)
        self.repair_capacity = BoundedSemaphore(1)

    @staticmethod
    def validate_source(source_code):
        if not isinstance(source_code, str):
            raise ValueError("source_code must be a string")
        try:
            source_code.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError("source_code must be valid UTF-8") from exc

    def sanitize(self, source_code: str):
        self.validate_source(source_code)
        if not self.capacity.acquire(blocking=False):
            raise BusyError("Sanitizer busy; retry later")
        try:
            return sanitize(source_code).to_dict()
        finally:
            self.capacity.release()

    def repair(self, source_code: str, max_attempts: int = 1):
        self.validate_source(source_code)
        if type(max_attempts) is not int or not 0 <= max_attempts <= 3:
            raise ValueError("max_attempts must be an integer in 0..3")
        if not self.repair_capacity.acquire(blocking=False):
            raise BusyError("Repair busy; retry later")
        if not self.capacity.acquire(blocking=False):
            self.repair_capacity.release()
            raise BusyError("Sanitizer busy; retry later")
        try:
            deferred = DeferredClient(self.client_factory)
            result = repair(source_code, deferred, max_attempts=max_attempts)
            client = deferred.client
            return {
                "report": result.final.to_dict(),
                "model": getattr(client, "model", None),
                "usage": getattr(client, "usage", []),
                "inference_events": getattr(client, "events", []),
            }
        finally:
            self.capacity.release()
            self.repair_capacity.release()

    def validate_project(
        self,
        files,
        contracts,
        requirements,
        evidence=None,
        rendered_html=None,
        attempts=None,
    ):
        from ..project_graph import validate_project

        if not self.capacity.acquire(blocking=False):
            raise BusyError("Project validator busy; retry later")
        try:
            return validate_project(
                files, contracts, requirements, evidence, rendered_html, attempts
            )
        finally:
            self.capacity.release()
