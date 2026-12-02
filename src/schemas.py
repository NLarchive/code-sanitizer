"""Serializable contracts shared by CLI, workflow, and future transports."""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Diagnostic:
    tool: str
    code: str
    message: str
    line: int = 0
    column: int = 0
    context: str = ""


@dataclass(frozen=True)
class StepRecord:
    number: int
    name: str
    status: str
    duration_ms: float


@dataclass
class Report:
    accepted: bool
    code: str
    changed: bool
    diagnostics: list[Diagnostic]
    transformations: list[str]
    steps: list[StepRecord]
    duration_ms: float
    input_sha256: str
    output_sha256: str
    inference_calls: int = 0
    sandbox_required: bool = True
    schema_version: str = "1.0"

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Options:
    max_bytes: int = 262144
    tool_timeout: float = 10.0
    format_code: bool = True
    fix_whitespace: bool = True

    def __post_init__(self):
        if type(self.max_bytes) is not int or not 1 <= self.max_bytes <= 1048576:
            raise ValueError("max_bytes must be between 1 and 1048576")
        if (
            type(self.tool_timeout) not in (int, float)
            or not 0 < self.tool_timeout <= 60
        ):
            raise ValueError("tool_timeout must be between 0 and 60 seconds")
        if type(self.format_code) is not bool or type(self.fix_whitespace) is not bool:
            raise ValueError("format_code and fix_whitespace must be booleans")
