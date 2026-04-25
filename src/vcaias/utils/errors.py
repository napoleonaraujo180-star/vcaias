"""VCAIAS custom exception hierarchy."""


class VcaiasError(Exception):
    """Base exception for all VCAIAS errors."""

    def __init__(self, message: str, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class GitError(VcaiasError):
    """Errors related to Git operations."""

    def __init__(self, message: str) -> None:
        super().__init__(f"Git error: {message}", exit_code=128)


class AIProviderError(VcaiasError):
    """Errors related to AI provider communication."""

    def __init__(self, message: str, provider: str = "unknown") -> None:
        super().__init__(f"AI provider error ({provider}): {message}", exit_code=2)
        self.provider = provider


class ConfigError(VcaiasError):
    """Errors related to configuration loading or validation."""

    def __init__(self, message: str) -> None:
        super().__init__(f"Configuration error: {message}", exit_code=3)


class AnalysisError(VcaiasError):
    """Errors during code analysis."""

    def __init__(self, message: str) -> None:
        super().__init__(f"Analysis error: {message}", exit_code=4)


class PluginError(VcaiasError):
    """Errors related to plugin loading or execution."""

    def __init__(self, message: str, plugin_name: str = "unknown") -> None:
        super().__init__(f"Plugin error ({plugin_name}): {message}", exit_code=6)
        self.plugin_name = plugin_name


class SecurityBlockError(VcaiasError):
    """Commit blocked due to critical security findings."""

    def __init__(self, message: str, findings_count: int = 0) -> None:
        super().__init__(
            f"Security block: {message} ({findings_count} critical finding(s))",
            exit_code=5,
        )
        self.findings_count = findings_count
