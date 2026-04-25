"""Finding and issue data models used across all VCAIAS analysis pipelines."""

from __future__ import annotations

import enum
import uuid

from pydantic import BaseModel, Field


class FindingCategory(str, enum.Enum):
    BUG = "BUG"
    STYLE = "STYLE"
    SECURITY = "SECURITY"
    DEPENDENCY = "DEPENDENCY"
    COMPLEXITY = "COMPLEXITY"


class Severity(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"

    @property
    def numeric(self) -> int:
        return {
            Severity.CRITICAL: 5,
            Severity.HIGH: 4,
            Severity.MEDIUM: 3,
            Severity.LOW: 2,
            Severity.INFO: 1,
        }[self]

    def __ge__(self, other: Severity) -> bool:
        return self.numeric >= other.numeric

    def __gt__(self, other: Severity) -> bool:
        return self.numeric > other.numeric

    def __le__(self, other: Severity) -> bool:
        return self.numeric <= other.numeric

    def __lt__(self, other: Severity) -> bool:
        return self.numeric < other.numeric


class Finding(BaseModel):
    """A single issue found during analysis."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    category: FindingCategory
    severity: Severity
    title: str
    description: str
    file_path: str
    line_start: int
    line_end: int | None = None
    suggestion: str | None = None
    confidence: float = 1.0
    source: str = ""  # e.g., "ai:anthropic", "static:bandit"
    cwe_id: str | None = None


class AnalysisReport(BaseModel):
    """Aggregated results from an analysis pipeline."""

    findings: list[Finding] = Field(default_factory=list)
    files_analyzed: int = 0
    analysis_time_ms: float = 0.0
    ai_provider_used: str | None = None

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.CRITICAL)

    @property
    def high_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.HIGH)

    @property
    def has_blocking_findings(self) -> bool:
        return self.critical_count > 0

    def findings_by_severity(self, severity: Severity) -> list[Finding]:
        return [f for f in self.findings if f.severity == severity]

    def findings_by_file(self, path: str) -> list[Finding]:
        return [f for f in self.findings if f.file_path == path]
