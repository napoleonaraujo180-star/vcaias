"""Pydantic configuration schema for VCAIAS."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProviderConfig(BaseModel):
    model: str = ""
    api_key_env: str = ""
    host: str = ""


class AIConfig(BaseModel):
    enabled: bool = True
    primary_provider: str = "anthropic"
    fallback_order: list[str] = Field(default_factory=lambda: ["openai", "ollama"])
    timeout_seconds: int = 8
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)


class PreCommitConfig(BaseModel):
    enabled: bool = True
    severity_threshold: str = "medium"
    max_findings_before_block: int = 3
    languages: list[str] = Field(
        default_factory=lambda: [
            "python", "javascript", "typescript", "java", "go", "rust", "c", "cpp",
        ]
    )
    context_lines: int = 20


class CacheConfig(BaseModel):
    enabled: bool = True
    ttl_hours: int = 24


class AnalysisConfig(BaseModel):
    pre_commit: PreCommitConfig = Field(default_factory=PreCommitConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)


class SecurityConfig(BaseModel):
    enabled: bool = True
    block_on_critical: bool = True
    ai_augmentation: bool = True
    cve_check: bool = True
    license_check: bool = True
    allowed_licenses: list[str] = Field(
        default_factory=lambda: ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"]
    )
    custom_rules: list[dict] = Field(default_factory=list)


class MergeConfig(BaseModel):
    predict_before_merge: bool = True
    semantic_analysis: bool = True
    divergence_alert_days: int = 7


class DocsConfig(BaseModel):
    enabled: bool = True
    auto_generate_on_commit: bool = True
    auto_commit_docs: bool = False
    ask_context_questions: bool = True
    max_questions: int = 3
    output_format: str = "markdown"
    templates: dict[str, str] = Field(default_factory=dict)
    sections: list[str] = Field(
        default_factory=lambda: [
            "overview", "installation", "usage", "api_reference", "configuration", "examples",
        ]
    )


class PluginsConfig(BaseModel):
    enabled: bool = True


class VcaiasConfig(BaseModel):
    """Root configuration model for VCAIAS."""

    ai: AIConfig = Field(default_factory=AIConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    merge: MergeConfig = Field(default_factory=MergeConfig)
    docs: DocsConfig = Field(default_factory=DocsConfig)
    plugins: PluginsConfig = Field(default_factory=PluginsConfig)
