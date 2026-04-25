"""Default configuration values for VCAIAS."""

DEFAULTS: dict = {
    "vcaias": {
        "version": 1,
    },
    "ai": {
        "enabled": True,
        "primary_provider": "anthropic",
        "fallback_order": ["openai", "ollama"],
        "timeout_seconds": 8,
        "providers": {
            "anthropic": {
                "model": "claude-sonnet-4-20250514",
                "api_key_env": "ANTHROPIC_API_KEY",
            },
            "openai": {
                "model": "gpt-4o",
                "api_key_env": "OPENAI_API_KEY",
            },
            "ollama": {
                "model": "codellama:13b",
                "host": "http://localhost:11434",
            },
        },
    },
    "analysis": {
        "pre_commit": {
            "enabled": True,
            "severity_threshold": "medium",
            "max_findings_before_block": 3,
            "languages": [
                "python",
                "javascript",
                "typescript",
                "java",
                "go",
                "rust",
                "c",
                "cpp",
            ],
            "context_lines": 20,
        },
        "cache": {
            "enabled": True,
            "ttl_hours": 24,
        },
    },
    "security": {
        "enabled": True,
        "block_on_critical": True,
        "ai_augmentation": True,
        "cve_check": True,
        "license_check": True,
        "allowed_licenses": ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"],
        "custom_rules": [],
    },
    "merge": {
        "predict_before_merge": True,
        "semantic_analysis": True,
        "divergence_alert_days": 7,
    },
    "docs": {
        "enabled": True,
        "auto_generate_on_commit": True,
        "auto_commit_docs": False,
        "ask_context_questions": True,
        "max_questions": 3,
        "output_format": "markdown",
        "templates": {},
        "sections": [
            "overview",
            "installation",
            "usage",
            "api_reference",
            "configuration",
            "examples",
        ],
    },
    "plugins": {
        "enabled": True,
    },
}
