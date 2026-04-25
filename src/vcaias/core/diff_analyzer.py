"""Diff parsing and semantic analysis.

Transforms staged files + tree-sitter parse results into enriched analysis
context that includes which functions were modified and produces diff
snippets ready to feed to the LLM.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vcaias.ai.prompt_builder import FileContext
from vcaias.analysis.language_support import LanguageRegistry, default_registry
from vcaias.analysis.tree_sitter_parser import FunctionNode, TreeSitterParser
from vcaias.git.staging import StagedFile
from vcaias.utils.logging import get_logger

logger = get_logger("core.diff_analyzer")


@dataclass
class EnrichedFileDiff:
    """A staged file with enriched semantic analysis."""

    path: str
    language: str
    staged_file: StagedFile
    changed_functions: list[FunctionNode] = field(default_factory=list)
    changed_line_ranges: list[tuple[int, int]] = field(default_factory=list)

    def to_file_context(self) -> FileContext:
        """Convert to the FileContext format used by prompt builders."""
        return FileContext(
            path=self.path,
            language=self.language,
            diff=self.staged_file.diff_text,
            changed_functions=[f.name for f in self.changed_functions],
        )


class DiffAnalyzer:
    """Analyzes staged file diffs and enriches them with semantic context."""

    def __init__(
        self,
        language_registry: LanguageRegistry | None = None,
        parser: TreeSitterParser | None = None,
    ) -> None:
        self._registry = language_registry or default_registry
        self._parser = parser or TreeSitterParser(self._registry)

    @property
    def language_registry(self) -> LanguageRegistry:
        """Access the language registry used to detect languages."""
        return self._registry

    def analyze(self, staged_file: StagedFile) -> EnrichedFileDiff:
        """Analyze a single staged file and return enriched diff info."""
        language = self._registry.detect_language(staged_file.path)
        language_name = language.name if language else "unknown"

        changed_ranges = staged_file.changed_line_ranges
        changed_functions: list[FunctionNode] = []

        # Skip deleted files and non-source files
        if staged_file.is_deleted or language is None or staged_file.new_content is None:
            return EnrichedFileDiff(
                path=staged_file.path,
                language=language_name,
                staged_file=staged_file,
                changed_line_ranges=changed_ranges,
            )

        # Parse and extract changed functions
        parse_result = self._parser.parse(staged_file.new_content, language_name)
        if parse_result.is_success and changed_ranges:
            changed_functions = self._parser.extract_changed_functions(
                parse_result, changed_ranges
            )
        elif parse_result.error:
            logger.debug("Parse skipped for %s: %s", staged_file.path, parse_result.error)

        return EnrichedFileDiff(
            path=staged_file.path,
            language=language_name,
            staged_file=staged_file,
            changed_functions=changed_functions,
            changed_line_ranges=changed_ranges,
        )

    def analyze_all(self, staged_files: list[StagedFile]) -> list[EnrichedFileDiff]:
        """Analyze all staged files."""
        return [self.analyze(f) for f in staged_files]


def deduplicate_findings(findings: list) -> list:
    """Remove duplicate findings based on file + line + category.

    When two findings share the same file, overlapping line range, and
    category, keep the one with higher confidence. Sources are merged.
    """
    if not findings:
        return []

    # Group by (file, category)
    groups: dict[tuple[str, str], list] = {}
    for f in findings:
        key = (f.file_path, f.category.value)
        groups.setdefault(key, []).append(f)

    deduplicated = []
    for group in groups.values():
        # Sort by confidence desc so the highest-confidence is kept
        group.sort(key=lambda f: f.confidence, reverse=True)
        kept: list = []
        for finding in group:
            f_start = finding.line_start
            f_end = finding.line_end or finding.line_start
            duplicate_of = None
            for k in kept:
                k_start = k.line_start
                k_end = k.line_end or k.line_start
                if f_start <= k_end and k_start <= f_end:
                    duplicate_of = k
                    break
            if duplicate_of is None:
                kept.append(finding)
            else:
                # Merge sources
                if finding.source and finding.source not in duplicate_of.source:
                    merged_source = f"{duplicate_of.source}+{finding.source}"
                    idx = kept.index(duplicate_of)
                    kept[idx] = duplicate_of.model_copy(update={"source": merged_source})

        deduplicated.extend(kept)

    return deduplicated
