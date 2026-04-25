"""Merge conflict prediction engine.

Orchestrates the three layers of merge conflict analysis:

1. **Textual** -- dry-run ``pygit2.merge_trees`` to find Git-level conflicts.
2. **Structural** -- parse both sides with tree-sitter to find overlapping
   function modifications (files touched on both sides without a textual
   conflict are still "semantic conflict risks").
3. **AI** -- feed the dual diffs to the LLM with the merge-prediction
   prompt and collect narrative resolution suggestions.

The engine is async because the AI step is async; the git + tree-sitter
steps are synchronous and fast.
"""

from __future__ import annotations

import asyncio
import enum
import time
from dataclasses import dataclass, field

from vcaias.ai.prompt_builder import MergeContext, build_merge_predict_prompt
from vcaias.ai.registry import ProviderRegistry
from vcaias.ai.response_parser import parse_merge_prediction_response
from vcaias.analysis.language_support import LanguageRegistry, default_registry
from vcaias.analysis.tree_sitter_parser import FunctionNode, TreeSitterParser
from vcaias.git.branches import (
    BranchRef,
    DivergenceInfo,
    analyze_divergence,
    current_branch_ref,
    diff_file_between,
    get_file_at_commit,
    resolve_branch,
)
from vcaias.git.merge_sim import MergeSimulation, TextualConflict, simulate_merge
from vcaias.git.repository import VcaiasRepo
from vcaias.utils.logging import get_logger

logger = get_logger("core.merge_predictor")


class RiskLevel(str, enum.Enum):
    """Overall risk level for a predicted merge."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def numeric(self) -> int:
        return {
            RiskLevel.LOW: 1,
            RiskLevel.MEDIUM: 2,
            RiskLevel.HIGH: 3,
            RiskLevel.CRITICAL: 4,
        }[self]

    def __ge__(self, other: RiskLevel) -> bool:
        return self.numeric >= other.numeric

    def __gt__(self, other: RiskLevel) -> bool:
        return self.numeric > other.numeric

    def __le__(self, other: RiskLevel) -> bool:
        return self.numeric <= other.numeric

    def __lt__(self, other: RiskLevel) -> bool:
        return self.numeric < other.numeric


def _parse_risk(value: str) -> RiskLevel:
    mapping = {e.value: e for e in RiskLevel}
    return mapping.get(str(value).upper(), RiskLevel.LOW)


@dataclass
class SemanticRisk:
    """A non-textual conflict risk produced by structural or AI analysis."""

    file_path: str
    description: str
    severity: RiskLevel = RiskLevel.MEDIUM
    resolution_suggestion: str = ""
    source: str = "structural"  # "structural" | f"ai:{provider}"
    overlapping_functions: list[str] = field(default_factory=list)


@dataclass
class MergePrediction:
    """Aggregate prediction output presented to the user."""

    source: BranchRef
    target: BranchRef
    divergence: DivergenceInfo
    simulation: MergeSimulation
    textual_conflicts: list[TextualConflict]
    semantic_risks: list[SemanticRisk]
    risk_level: RiskLevel
    summary: str
    resolution_suggestions: list[str]
    ai_provider_used: str | None
    analysis_time_ms: float

    @property
    def is_clean(self) -> bool:
        return (
            not self.textual_conflicts
            and not self.semantic_risks
            and not self.simulation.unrelated_histories
        )

    @property
    def should_prompt_before_merge(self) -> bool:
        """Whether the CLI should ask for confirmation before merging."""
        return self.risk_level >= RiskLevel.HIGH


# Keep diffs sent to the LLM bounded to stay under the token budget
_MAX_DIFF_CHARS_PER_FILE = 6000
_MAX_AI_FILES = 5


class MergePredictor:
    """Predicts textual + semantic conflicts for a proposed merge."""

    def __init__(
        self,
        repo: VcaiasRepo,
        registry: ProviderRegistry | None = None,
        language_registry: LanguageRegistry | None = None,
        tree_sitter_parser: TreeSitterParser | None = None,
        ai_timeout: float = 8.0,
        divergence_alert_days: int = 7,
        enable_semantic: bool = True,
    ) -> None:
        self._repo = repo
        self._registry = registry
        self._lang_registry = language_registry or default_registry
        self._parser = tree_sitter_parser or TreeSitterParser(self._lang_registry)
        self._ai_timeout = ai_timeout
        self._divergence_alert_days = divergence_alert_days
        self._enable_semantic = enable_semantic

    async def predict(
        self,
        target_branch: str,
        source_branch: str | None = None,
    ) -> MergePrediction:
        """Predict the outcome of merging ``target_branch`` into ``source``.

        If ``source_branch`` is None, the current HEAD is used.
        """
        start = time.perf_counter()

        if source_branch is None:
            source_ref = current_branch_ref(self._repo)
        else:
            source_ref = resolve_branch(self._repo, source_branch)

        target_ref = resolve_branch(self._repo, target_branch)

        divergence = analyze_divergence(self._repo, source_ref, target_ref)
        simulation = simulate_merge(
            self._repo,
            source_ref.commit_id,
            target_ref.commit_id,
            divergence.merge_base,
        )

        # Structural (tree-sitter) semantic risk detection on non-conflicting
        # files that were modified on both sides.
        structural_risks: list[SemanticRisk] = []
        conflicting_paths = {c.path for c in simulation.textual_conflicts}
        candidates = sorted(simulation.modified_both_sides - conflicting_paths)

        if self._enable_semantic:
            for path in candidates:
                risk = self._structural_risk_for_file(path, divergence)
                if risk is not None:
                    structural_risks.append(risk)

        # AI semantic analysis
        ai_risks: list[SemanticRisk] = []
        ai_summary = ""
        ai_risk_level: RiskLevel | None = None
        provider_used: str | None = None

        if self._enable_semantic and self._registry and candidates:
            ai_risks, ai_summary, ai_risk_level, provider_used = await self._run_ai(
                source_ref,
                target_ref,
                divergence,
                candidates,
            )

        # Merge structural + AI risks, letting AI override severity when both
        # describe the same file.
        semantic_risks = _merge_risks(structural_risks, ai_risks)

        risk_level = self._compute_risk_level(
            simulation, semantic_risks, divergence, ai_risk_level
        )
        summary = self._build_summary(
            source_ref, target_ref, simulation, semantic_risks, divergence, ai_summary
        )
        suggestions = self._collect_suggestions(semantic_risks, simulation, divergence)

        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "Merge prediction: %s <- %s, risk=%s, textual=%d, semantic=%d, %.0fms",
            source_ref.name,
            target_ref.name,
            risk_level.value,
            len(simulation.textual_conflicts),
            len(semantic_risks),
            elapsed_ms,
        )

        return MergePrediction(
            source=source_ref,
            target=target_ref,
            divergence=divergence,
            simulation=simulation,
            textual_conflicts=list(simulation.textual_conflicts),
            semantic_risks=semantic_risks,
            risk_level=risk_level,
            summary=summary,
            resolution_suggestions=suggestions,
            ai_provider_used=provider_used,
            analysis_time_ms=elapsed_ms,
        )

    # ------------------------------------------------------------------
    # Structural analysis
    # ------------------------------------------------------------------

    def _structural_risk_for_file(
        self, path: str, divergence: DivergenceInfo
    ) -> SemanticRisk | None:
        """Detect overlapping function modifications via tree-sitter.

        Returns None when neither side has identifiable function overlap
        (e.g., language not supported, or edits are in separate functions).
        """
        language = self._lang_registry.detect_language(path)
        if language is None:
            return None

        ours_bytes = get_file_at_commit(self._repo, divergence.source.commit_id, path)
        theirs_bytes = get_file_at_commit(self._repo, divergence.target.commit_id, path)

        if ours_bytes is None or theirs_bytes is None:
            return None

        ours_parse = self._parser.parse(ours_bytes, language.name)
        theirs_parse = self._parser.parse(theirs_bytes, language.name)

        if not ours_parse.is_success or not theirs_parse.is_success:
            return None

        overlap = _overlapping_function_names(ours_parse.functions, theirs_parse.functions)
        if not overlap:
            return None

        return SemanticRisk(
            file_path=path,
            description=(
                f"Both branches modified the same function(s) in {path}: "
                f"{', '.join(sorted(overlap))}. "
                "Even though Git did not produce a textual conflict, the "
                "changes may interact semantically."
            ),
            severity=RiskLevel.MEDIUM,
            resolution_suggestion=(
                "Review both sides of the function body before merging and "
                "add a regression test exercising the merged behaviour."
            ),
            source="structural",
            overlapping_functions=sorted(overlap),
        )

    # ------------------------------------------------------------------
    # AI analysis
    # ------------------------------------------------------------------

    async def _run_ai(
        self,
        source: BranchRef,
        target: BranchRef,
        divergence: DivergenceInfo,
        candidate_files: list[str],
    ) -> tuple[list[SemanticRisk], str, RiskLevel | None, str | None]:
        if not self._registry:
            return [], "", None, None

        bounded = candidate_files[:_MAX_AI_FILES]
        source_diffs: dict[str, str] = {}
        target_diffs: dict[str, str] = {}
        for path in bounded:
            src = diff_file_between(
                self._repo, divergence.merge_base, source.commit_id, path
            )
            tgt = diff_file_between(
                self._repo, divergence.merge_base, target.commit_id, path
            )
            source_diffs[path] = _truncate(src, _MAX_DIFF_CHARS_PER_FILE)
            target_diffs[path] = _truncate(tgt, _MAX_DIFF_CHARS_PER_FILE)

        context = MergeContext(
            source_branch=source.name,
            target_branch=target.name,
            overlapping_files=bounded,
            source_diffs=source_diffs,
            target_diffs=target_diffs,
            commits_ahead=divergence.commits_ahead,
            commits_behind=divergence.commits_behind,
        )
        messages = build_merge_predict_prompt(context)

        try:
            response = await asyncio.wait_for(
                self._registry.complete_with_fallback(
                    messages,
                    response_format="json",
                    max_tokens=2048,
                ),
                timeout=self._ai_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("AI merge prediction timed out after %.1fs", self._ai_timeout)
            return [], "", None, None

        if response is None:
            logger.debug("AI providers unavailable for merge prediction")
            return [], "", None, None

        parsed = parse_merge_prediction_response(response)
        risks_data = parsed.get("semantic_risks", [])
        risks: list[SemanticRisk] = []
        for item in risks_data:
            if not isinstance(item, dict):
                continue
            risks.append(
                SemanticRisk(
                    file_path=str(item.get("file_path", "")),
                    description=str(item.get("description", "")),
                    severity=_parse_risk(item.get("severity", "MEDIUM")),
                    resolution_suggestion=str(item.get("resolution_suggestion", "")),
                    source=f"ai:{response.provider}",
                )
            )

        summary = str(parsed.get("summary", ""))
        risk_level = _parse_risk(parsed.get("overall_risk", "LOW"))
        return risks, summary, risk_level, response.provider

    # ------------------------------------------------------------------
    # Aggregation helpers
    # ------------------------------------------------------------------

    def _compute_risk_level(
        self,
        simulation: MergeSimulation,
        semantic_risks: list[SemanticRisk],
        divergence: DivergenceInfo,
        ai_risk: RiskLevel | None,
    ) -> RiskLevel:
        level = RiskLevel.LOW

        if simulation.unrelated_histories:
            level = RiskLevel.CRITICAL
            return level

        if simulation.textual_conflicts:
            level = RiskLevel.HIGH
            # Modify/delete and rename/rename are particularly nasty
            if any(
                c.kind in ("modify/delete", "rename/rename")
                for c in simulation.textual_conflicts
            ):
                level = RiskLevel.CRITICAL

        for risk in semantic_risks:
            if risk.severity > level:
                level = risk.severity

        if ai_risk is not None and ai_risk > level:
            level = ai_risk

        days = divergence.days_since_divergence
        if (
            days is not None
            and days >= self._divergence_alert_days
            and level < RiskLevel.MEDIUM
        ):
            level = RiskLevel.MEDIUM

        return level

    def _build_summary(
        self,
        source: BranchRef,
        target: BranchRef,
        simulation: MergeSimulation,
        semantic_risks: list[SemanticRisk],
        divergence: DivergenceInfo,
        ai_summary: str,
    ) -> str:
        if simulation.unrelated_histories:
            return (
                f"Branches {source.name} and {target.name} have unrelated "
                "histories; a merge would require --allow-unrelated-histories."
            )
        if simulation.fast_forward:
            return (
                f"Merging {target.name} into {source.name} is a fast-forward; "
                "no conflicts are possible."
            )

        parts: list[str] = []
        if simulation.textual_conflicts:
            parts.append(
                f"{len(simulation.textual_conflicts)} textual conflict(s)"
            )
        if semantic_risks:
            parts.append(f"{len(semantic_risks)} semantic risk(s)")

        days = divergence.days_since_divergence
        if days is not None and days >= self._divergence_alert_days:
            parts.append(f"branches diverged {days} day(s) ago")

        if not parts:
            base = (
                f"No conflicts detected merging {target.name} into "
                f"{source.name}."
            )
        else:
            base = (
                f"Merging {target.name} into {source.name}: " + ", ".join(parts) + "."
            )

        if ai_summary:
            return f"{base} {ai_summary}".strip()
        return base

    def _collect_suggestions(
        self,
        semantic_risks: list[SemanticRisk],
        simulation: MergeSimulation,
        divergence: DivergenceInfo,
    ) -> list[str]:
        out: list[str] = []
        if simulation.unrelated_histories:
            out.append(
                "Histories are unrelated. If this is intentional, use "
                "`git merge --allow-unrelated-histories`; otherwise the "
                "target branch may be the wrong one."
            )
            return out

        if simulation.textual_conflicts:
            out.append(
                f"Resolve {len(simulation.textual_conflicts)} textual "
                "conflict(s) during the merge; consider pulling the target "
                "branch first to surface them in your working tree."
            )

        for risk in semantic_risks:
            if risk.resolution_suggestion:
                out.append(f"[{risk.file_path}] {risk.resolution_suggestion}")

        days = divergence.days_since_divergence
        if days is not None and days >= self._divergence_alert_days:
            out.append(
                f"Branches have diverged for {days} day(s); consider "
                "rebasing onto the target before merging to keep the history "
                "linear."
            )
        return out


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _overlapping_function_names(
    ours: list[FunctionNode], theirs: list[FunctionNode]
) -> set[str]:
    """Return names of functions present on both sides with the same identifier.

    We rely on name-based matching rather than byte-position so renames or
    reordering don't produce false positives.
    """
    ours_names = {f.name for f in ours if f.name and f.name != "<anonymous>"}
    theirs_names = {f.name for f in theirs if f.name and f.name != "<anonymous>"}
    return ours_names & theirs_names


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    # Keep the header + tail so the LLM sees both ends of the diff
    head = text[: max_chars - 200]
    tail = text[-200:]
    return f"{head}\n... [truncated {len(text) - max_chars} chars] ...\n{tail}"


def _merge_risks(
    structural: list[SemanticRisk], ai: list[SemanticRisk]
) -> list[SemanticRisk]:
    """Merge structural and AI risks, preferring AI severity + description when both cover the same file."""
    merged: dict[str, SemanticRisk] = {r.file_path: r for r in structural}
    for risk in ai:
        existing = merged.get(risk.file_path)
        if existing is None:
            merged[risk.file_path] = risk
            continue
        # Promote severity to the max; prefer the AI description/suggestion
        # since it is usually richer than the structural placeholder.
        combined_severity = (
            risk.severity if risk.severity > existing.severity else existing.severity
        )
        merged[risk.file_path] = SemanticRisk(
            file_path=risk.file_path,
            description=risk.description or existing.description,
            severity=combined_severity,
            resolution_suggestion=(
                risk.resolution_suggestion or existing.resolution_suggestion
            ),
            source=f"{existing.source}+{risk.source}",
            overlapping_functions=existing.overlapping_functions,
        )
    return list(merged.values())
