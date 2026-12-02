from dataclasses import dataclass, field
from ..schemas import Diagnostic, Options, StepRecord


@dataclass
class Context:
    original: str
    options: Options
    code: str = ""
    baseline: str = ""
    fingerprint: str = ""
    blocked: bool = False
    diagnostics: list[Diagnostic] = field(default_factory=list)
    transformations: list[str] = field(default_factory=list)
    steps: list[StepRecord] = field(default_factory=list)
    input_sha256: str = ""
    output_sha256: str = ""

    def reject(self, diagnostic: Diagnostic):
        self.blocked = True
        self.diagnostics.append(diagnostic)
