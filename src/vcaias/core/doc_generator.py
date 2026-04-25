"""AI documentation generation engine.

Supports two trigger modes:
- Post-commit: called after vcaias commit with the list of staged files
- Standalone: called from vcaias docs command
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from vcaias.ai.prompt_builder import DocContext, build_doc_generate_prompt
from vcaias.ai.registry import ProviderRegistry, create_registry_from_config
from vcaias.ai.response_parser import parse_doc_generation_response
from vcaias.analysis.language_support import default_registry as lang_registry
from vcaias.analysis.tree_sitter_parser import TreeSitterParser
from vcaias.config.schema import VcaiasConfig
from vcaias.git.repository import VcaiasRepo
from vcaias.git.staging import StagedFile
from vcaias.utils.logging import get_logger

logger = get_logger("core.doc_generator")

_IGNORE_DIRS = {".git", "__pycache__", ".vcaias", "node_modules", ".tox", "venv", ".venv", "dist", "build"}
_IGNORE_EXTENSIONS = {".pyc", ".pyo", ".so", ".dll", ".exe", ".o", ".a", ".lib"}
_DOC_EXTENSIONS = {".md", ".rst"}

# LLM timeout multiplier relative to the base AI timeout (docs need more tokens)
_DOC_TIMEOUT_MULTIPLIER = 2.5


class DocTrigger:
    NEW_PROJECT = "new_project"
    NEW_FEATURE = "new_feature"
    MANUAL_GENERATE = "manual_generate"
    MANUAL_UPDATE = "manual_update"


@dataclass
class GeneratedSection:
    heading: str
    content: str


@dataclass
class DocGenerationResult:
    """Outcome of a documentation generation pass."""

    trigger: str
    title: str
    content: str
    sections: list[GeneratedSection]
    pending_questions: list[dict]
    target_path: Path
    ai_provider_used: str | None = None
    is_update: bool = False
    existing_content: str = ""

    @property
    def has_content(self) -> bool:
        return bool(self.content or self.sections)

    @property
    def full_markdown(self) -> str:
        """Assemble final markdown from content or sections."""
        if self.content:
            return self.content
        parts: list[str] = []
        if self.title:
            parts.append(f"# {self.title}\n")
        for section in self.sections:
            parts.append(f"\n## {section.heading}\n\n{section.content}")
        return "\n".join(parts)


class DocGenerator:
    """Generates and updates project documentation using AI analysis."""

    def __init__(
        self,
        repo: VcaiasRepo,
        config: VcaiasConfig,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self._repo = repo
        self._config = config
        self._registry = registry or (
            create_registry_from_config(config.ai) if config.ai.enabled else None
        )
        self._parser = TreeSitterParser()

    async def analyze_post_commit(
        self,
        staged_files: list[StagedFile],
        user_answers: dict[str, str] | None = None,
    ) -> DocGenerationResult | None:
        """Post-commit documentation trigger.

        Returns None if docs are disabled, not triggered, or AI unavailable.
        """
        if not self._config.docs.enabled or not self._config.docs.auto_generate_on_commit:
            return None

        trigger = self._detect_post_commit_trigger(staged_files)
        if trigger is None:
            return None

        return await self._generate(
            trigger,
            staged_files=staged_files,
            user_answers=user_answers or {},
        )

    async def generate_standalone(
        self,
        scope: str | None = None,
        update_only: bool = False,
        user_answers: dict[str, str] | None = None,
    ) -> DocGenerationResult | None:
        """Standalone documentation generation (vcaias docs command)."""
        if not self._config.docs.enabled:
            return None

        trigger = DocTrigger.MANUAL_UPDATE if update_only else DocTrigger.MANUAL_GENERATE
        return await self._generate(
            trigger,
            scope=scope,
            user_answers=user_answers or {},
        )

    # --- Internal pipeline ---------------------------------------------------

    async def _generate(
        self,
        trigger: str,
        staged_files: list[StagedFile] | None = None,
        scope: str | None = None,
        user_answers: dict[str, str] | None = None,
    ) -> DocGenerationResult | None:
        if not self._registry:
            logger.warning("No AI registry available for documentation generation")
            return None

        target_path = self._resolve_target_path(scope)

        existing_content = ""
        is_update = target_path.is_file()
        if is_update:
            try:
                existing_content = target_path.read_text(encoding="utf-8")
            except OSError:
                pass

        file_summaries = await self._build_file_summaries(staged_files, scope)

        context = DocContext(
            is_new_project=(
                trigger in (DocTrigger.NEW_PROJECT, DocTrigger.MANUAL_GENERATE)
                and not is_update
            ),
            is_new_feature=(trigger == DocTrigger.NEW_FEATURE),
            project_name=self._repo.workdir.name,
            file_summaries=file_summaries,
            existing_readme=existing_content[:4000],
            user_answers=user_answers or {},
        )

        messages = build_doc_generate_prompt(context)
        timeout = float(self._config.ai.timeout_seconds) * _DOC_TIMEOUT_MULTIPLIER

        try:
            response = await asyncio.wait_for(
                self._registry.complete_with_fallback(
                    messages,
                    max_tokens=4096,
                    temperature=0.3,
                    response_format="json",
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("Documentation generation timed out after %.0fs", timeout)
            return None

        if response is None:
            logger.warning("All AI providers failed during documentation generation")
            return None

        parsed = parse_doc_generation_response(response)
        sections = [
            GeneratedSection(
                heading=s.get("heading", ""),
                content=s.get("content", ""),
            )
            for s in parsed.get("sections", [])
        ]

        return DocGenerationResult(
            trigger=trigger,
            title=parsed.get("title", ""),
            content=parsed.get("content", ""),
            sections=sections,
            pending_questions=parsed.get("questions", []),
            target_path=target_path,
            ai_provider_used=response.provider,
            is_update=is_update,
            existing_content=existing_content,
        )

    # --- Trigger detection ---------------------------------------------------

    def _detect_post_commit_trigger(self, staged_files: list[StagedFile]) -> str | None:
        """Determine if and what kind of docs should be generated after a commit."""
        workdir = self._repo.workdir
        readme_path = workdir / "README.md"

        if not readme_path.exists():
            return DocTrigger.NEW_PROJECT

        if self._has_new_feature_signal(staged_files):
            return DocTrigger.NEW_FEATURE

        return None

    def _has_new_feature_signal(self, staged_files: list[StagedFile]) -> bool:
        """True when newly added files suggest a significant feature was introduced."""
        if not staged_files:
            return False

        new_file_count = sum(1 for sf in staged_files if sf.is_added)
        if new_file_count >= 2:
            return True

        # A new class definition in the diff is also a strong signal
        for sf in staged_files:
            if sf.diff_text and "\n+class " in sf.diff_text:
                return True

        return False

    # --- File summarisation --------------------------------------------------

    def _resolve_target_path(self, scope: str | None) -> Path:
        workdir = self._repo.workdir
        if scope:
            scope_path = Path(scope)
            if not scope_path.is_absolute():
                scope_path = workdir / scope_path
            return (scope_path / "README.md") if scope_path.is_dir() else scope_path
        return workdir / "README.md"

    async def _build_file_summaries(
        self,
        staged_files: list[StagedFile] | None,
        scope: str | None,
    ) -> list[str]:
        summaries: list[str] = []

        if staged_files:
            for sf in staged_files[:10]:
                if sf.new_content and not sf.is_deleted:
                    lang = lang_registry.detect_language(sf.path)
                    summary = self._summarize_content(
                        sf.path, sf.new_content, lang.name if lang else "unknown"
                    )
                    if summary:
                        summaries.append(summary)
        else:
            for path in self._collect_source_files(scope)[:15]:
                try:
                    content = path.read_bytes()
                    rel = str(path.relative_to(self._repo.workdir))
                    lang = lang_registry.detect_language(str(path))
                    summary = self._summarize_content(
                        rel, content, lang.name if lang else "unknown"
                    )
                    if summary:
                        summaries.append(summary)
                except OSError:
                    continue

        return summaries

    def _summarize_content(self, path: str, content: bytes, lang_name: str) -> str:
        if isinstance(content, str):
            content = content.encode("utf-8", errors="replace")

        result = self._parser.parse(content, lang_name)
        if result.is_success and result.functions:
            names = [f.name for f in result.functions[:6]]
            return f"{path} ({lang_name}): {', '.join(names)}"

        lines = content.count(b"\n")
        return f"{path} ({lang_name}): {lines} lines"

    def _collect_source_files(self, scope: str | None) -> list[Path]:
        root = self._repo.workdir
        if scope:
            candidate = root / scope
            if candidate.is_dir():
                root = candidate
            elif candidate.parent.is_dir():
                root = candidate.parent

        files: list[Path] = []
        try:
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                if any(part in _IGNORE_DIRS for part in path.parts):
                    continue
                if path.suffix in _IGNORE_EXTENSIONS or path.suffix in _DOC_EXTENSIONS:
                    continue
                files.append(path)
        except OSError:
            pass
        return files
