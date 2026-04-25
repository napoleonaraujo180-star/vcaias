"""Prompt templates and construction for each VCAIAS analysis type.

Each analysis type (pre-commit, merge prediction, security scan, doc generation)
has a dedicated prompt builder that accepts context and produces AIMessage lists.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vcaias.ai.base import AIMessage


@dataclass(frozen=True)
class FileContext:
    """Context about a single file being analyzed."""

    path: str
    language: str
    diff: str
    changed_functions: list[str] = field(default_factory=list)
    full_content: str = ""


@dataclass(frozen=True)
class MergeContext:
    """Context for merge conflict prediction."""

    source_branch: str
    target_branch: str
    overlapping_files: list[str] = field(default_factory=list)
    source_diffs: dict[str, str] = field(default_factory=dict)
    target_diffs: dict[str, str] = field(default_factory=dict)
    commits_ahead: int = 0
    commits_behind: int = 0


@dataclass(frozen=True)
class DocContext:
    """Context for documentation generation."""

    is_new_project: bool = False
    is_new_feature: bool = False
    project_name: str = ""
    file_summaries: list[str] = field(default_factory=list)
    existing_readme: str = ""
    user_answers: dict[str, str] = field(default_factory=dict)


# --- System prompts ---

_SYSTEM_PRE_COMMIT = """\
You are VCAIAS, an AI code analysis assistant integrated into a version control system.
Your job is to analyze code diffs before they are committed and identify potential issues.

You MUST respond with valid JSON only. Return a JSON object with a single key "findings" \
containing an array of finding objects. Each finding must have these fields:
- "category": one of "BUG", "STYLE", "SECURITY", "DEPENDENCY", "COMPLEXITY"
- "severity": one of "CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"
- "title": short description (under 80 chars)
- "description": detailed explanation of the issue
- "file_path": the file path where the issue was found
- "line_start": the line number where the issue starts
- "line_end": the line number where the issue ends (or null if single line)
- "suggestion": a suggested fix (code snippet or description), or null

If no issues are found, return: {"findings": []}

Be precise. Only report genuine issues, not stylistic preferences. \
Prioritize bugs and security issues over style."""

_SYSTEM_MERGE_PREDICT = """\
You are VCAIAS, an AI merge conflict prediction assistant.
Your job is to analyze changes from two branches and predict if they will conflict \
when merged, including semantic conflicts that go beyond textual merge conflicts.

You MUST respond with valid JSON only. Return a JSON object with:
- "semantic_risks": array of risk objects, each with:
  - "file_path": the file affected
  - "description": what the semantic conflict is
  - "severity": one of "CRITICAL", "HIGH", "MEDIUM", "LOW"
  - "resolution_suggestion": how to resolve it
- "overall_risk": one of "LOW", "MEDIUM", "HIGH", "CRITICAL"
- "summary": a brief human-readable summary of the merge risk

If no semantic conflicts are detected, return: \
{"semantic_risks": [], "overall_risk": "LOW", "summary": "No semantic conflicts detected."}"""

_SYSTEM_SECURITY = """\
You are VCAIAS, an AI security analysis assistant.
Your job is to analyze code for security vulnerabilities, focusing on \
OWASP Top 10 issues, injection risks, hardcoded credentials, and insecure patterns.

You MUST respond with valid JSON only. Return a JSON object with a single key "findings" \
containing an array of finding objects. Each finding must have:
- "category": always "SECURITY"
- "severity": one of "CRITICAL", "HIGH", "MEDIUM", "LOW"
- "title": short description
- "description": detailed explanation including the specific vulnerability type
- "file_path": file path
- "line_start": line number
- "line_end": line number or null
- "suggestion": how to fix the vulnerability
- "cwe_id": the CWE identifier if applicable, or null

If no vulnerabilities are found, return: {"findings": []}"""

_SYSTEM_DOC_GENERATE = """\
You are VCAIAS, an AI documentation generation assistant.
Your job is to generate clear, useful documentation based on code analysis.

You MUST respond with valid JSON only. Return a JSON object with:
- "title": the document or section title
- "content": the full markdown documentation content
- "sections": array of section objects, each with:
  - "heading": section heading
  - "content": section markdown content
- "questions": array of questions to ask the user for more context (if needed), \
each with:
  - "question": the question text
  - "reason": why this information would improve the docs

Generate documentation that is practical and developer-focused. \
Include code examples where appropriate."""


def build_pre_commit_prompt(
    files: list[FileContext],
    project_rules: str = "",
) -> list[AIMessage]:
    """Build the prompt for pre-commit code analysis."""
    system = _SYSTEM_PRE_COMMIT
    if project_rules:
        system += f"\n\nProject-specific rules:\n{project_rules}"

    user_parts = ["Analyze the following staged changes for potential issues:\n"]
    for f in files:
        user_parts.append(f"## File: {f.path} (Language: {f.language})")
        if f.changed_functions:
            user_parts.append(f"Changed functions: {', '.join(f.changed_functions)}")
        user_parts.append(f"```diff\n{f.diff}\n```\n")

    return [
        AIMessage.system(system),
        AIMessage.user("\n".join(user_parts)),
    ]


def build_merge_predict_prompt(context: MergeContext) -> list[AIMessage]:
    """Build the prompt for merge conflict prediction."""
    user_parts = [
        f"Predict merge conflicts between branches:",
        f"  Source: {context.source_branch} ({context.commits_ahead} commits ahead)",
        f"  Target: {context.target_branch} ({context.commits_behind} commits behind)",
        f"\nOverlapping files modified on both branches: {', '.join(context.overlapping_files)}",
        "",
    ]

    for file_path in context.overlapping_files:
        user_parts.append(f"## {file_path}")
        if file_path in context.source_diffs:
            user_parts.append(f"### Changes on {context.source_branch}:")
            user_parts.append(f"```diff\n{context.source_diffs[file_path]}\n```")
        if file_path in context.target_diffs:
            user_parts.append(f"### Changes on {context.target_branch}:")
            user_parts.append(f"```diff\n{context.target_diffs[file_path]}\n```")
        user_parts.append("")

    return [
        AIMessage.system(_SYSTEM_MERGE_PREDICT),
        AIMessage.user("\n".join(user_parts)),
    ]


def build_security_prompt(files: list[FileContext]) -> list[AIMessage]:
    """Build the prompt for security vulnerability scanning."""
    user_parts = ["Scan the following code changes for security vulnerabilities:\n"]
    for f in files:
        user_parts.append(f"## File: {f.path} (Language: {f.language})")
        user_parts.append(f"```diff\n{f.diff}\n```\n")

    return [
        AIMessage.system(_SYSTEM_SECURITY),
        AIMessage.user("\n".join(user_parts)),
    ]


def build_doc_generate_prompt(context: DocContext) -> list[AIMessage]:
    """Build the prompt for documentation generation."""
    user_parts = []

    if context.is_new_project:
        user_parts.append(f"Generate README documentation for a new project: {context.project_name}")
    elif context.is_new_feature:
        user_parts.append("Generate documentation for a new feature added to the project.")
    else:
        user_parts.append("Update existing documentation based on code changes.")

    if context.existing_readme:
        user_parts.append(f"\nExisting README:\n```markdown\n{context.existing_readme}\n```")

    if context.file_summaries:
        user_parts.append("\nCode summaries:")
        for summary in context.file_summaries:
            user_parts.append(f"- {summary}")

    if context.user_answers:
        user_parts.append("\nAdditional context from the developer:")
        for question, answer in context.user_answers.items():
            user_parts.append(f"Q: {question}\nA: {answer}")

    return [
        AIMessage.system(_SYSTEM_DOC_GENERATE),
        AIMessage.user("\n".join(user_parts)),
    ]
