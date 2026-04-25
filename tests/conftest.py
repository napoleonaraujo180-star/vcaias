"""Shared test fixtures for VCAIAS tests."""

from __future__ import annotations

import json
from pathlib import Path

import pygit2
import pytest

from vcaias.ai.base import AIMessage, AIProvider, AIResponse, TokenUsage
from vcaias.ai.registry import ProviderRegistry
from vcaias.utils.errors import AIProviderError

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLE_CONFIGS_DIR = FIXTURES_DIR / "sample_configs"


@pytest.fixture
def fixtures_dir() -> Path:
    """Return the path to the test fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture
def sample_configs_dir() -> Path:
    """Return the path to sample config files."""
    return SAMPLE_CONFIGS_DIR


@pytest.fixture
def tmp_git_repo(tmp_path: Path) -> pygit2.Repository:
    """Create a temporary Git repository with an initial commit."""
    repo = pygit2.init_repository(str(tmp_path))

    # Create an initial file and commit
    readme = tmp_path / "README.md"
    readme.write_text("# Test Repo\n")

    repo.index.add("README.md")
    repo.index.write()

    sig = pygit2.Signature("Test User", "test@vcaias.dev")
    tree = repo.index.write_tree()
    repo.create_commit("HEAD", sig, sig, "Initial commit", tree, [])

    return repo


@pytest.fixture
def tmp_empty_repo(tmp_path: Path) -> pygit2.Repository:
    """Create a temporary empty Git repository (no commits)."""
    return pygit2.init_repository(str(tmp_path))


@pytest.fixture
def vcaias_repo(tmp_git_repo: pygit2.Repository):
    """Create a VcaiasRepo wrapping a temporary Git repo."""
    from vcaias.git.repository import VcaiasRepo

    return VcaiasRepo(tmp_git_repo)


# --- AI provider test doubles ------------------------------------------------


class MockProvider(AIProvider):
    """A mock AI provider used across tests."""

    def __init__(
        self,
        provider_name: str = "mock",
        available: bool = True,
        response_content: str = '{"findings": []}',
        should_fail: bool = False,
    ) -> None:
        self._name = provider_name
        self._available = available
        self._response_content = response_content
        self._should_fail = should_fail
        self.call_count = 0
        self.last_messages: list[AIMessage] | None = None

    @property
    def name(self) -> str:
        return self._name

    async def is_available(self) -> bool:
        return self._available

    async def complete(self, messages, **kwargs) -> AIResponse:
        self.call_count += 1
        self.last_messages = list(messages)
        if self._should_fail:
            raise AIProviderError("Mock failure", provider=self._name)
        return AIResponse(
            content=self._response_content,
            model="mock-model",
            provider=self._name,
            usage=TokenUsage(input_tokens=10, output_tokens=20),
            latency_ms=100.0,
        )


@pytest.fixture
def mock_provider_factory():
    """Factory that builds MockProvider with canned JSON findings payloads."""

    def _build(
        findings: list[dict] | None = None,
        *,
        name: str = "mock",
        should_fail: bool = False,
        available: bool = True,
    ) -> MockProvider:
        payload = {"findings": findings or []}
        return MockProvider(
            provider_name=name,
            response_content=json.dumps(payload),
            should_fail=should_fail,
            available=available,
        )

    return _build


@pytest.fixture
def registry_with_mock(mock_provider_factory):
    """Registry preloaded with a single MockProvider set as primary."""
    provider = mock_provider_factory([])
    registry = ProviderRegistry()
    registry.register(provider)
    registry.set_primary(provider.name)
    return registry, provider


# --- Staging helpers ---------------------------------------------------------


def _commit_all(repo: pygit2.Repository, message: str) -> pygit2.Oid:
    """Stage and commit everything currently in the workdir."""
    repo.index.add_all()
    repo.index.write()
    tree = repo.index.write_tree()
    sig = pygit2.Signature("Test User", "test@vcaias.dev")

    parents = []
    if not repo.is_empty:
        parents.append(repo.head.target)

    return repo.create_commit("HEAD", sig, sig, message, tree, parents)


@pytest.fixture
def stage_file(tmp_git_repo: pygit2.Repository):
    """Fixture returning a helper that creates/modifies a file and stages it."""
    workdir = Path(tmp_git_repo.workdir)

    def _stage(relative_path: str, content: str) -> Path:
        target = workdir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        tmp_git_repo.index.add(relative_path)
        tmp_git_repo.index.write()
        return target

    return _stage


@pytest.fixture
def commit_all(tmp_git_repo: pygit2.Repository):
    """Return a helper that commits everything in the workdir."""

    def _commit(message: str = "test commit") -> pygit2.Oid:
        return _commit_all(tmp_git_repo, message)

    return _commit


# --- Branch helpers ---------------------------------------------------------


class BranchBuilder:
    """Imperative helper for scripting branch histories inside a test repo."""

    def __init__(self, repo: pygit2.Repository) -> None:
        self.repo = repo
        self.workdir = Path(repo.workdir)
        self.signature = pygit2.Signature("Test User", "test@vcaias.dev")

    def write_and_commit(self, path: str, content: str, message: str) -> pygit2.Oid:
        """Write a file (overwriting) and commit it on the current branch."""
        target = self.workdir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self.repo.index.add(path)
        self.repo.index.write()
        tree = self.repo.index.write_tree()
        parents = [self.repo.head.target] if not self.repo.is_empty else []
        return self.repo.create_commit(
            "HEAD", self.signature, self.signature, message, tree, parents
        )

    def delete_and_commit(self, path: str, message: str) -> pygit2.Oid:
        """Delete a file and commit the removal."""
        target = self.workdir / path
        if target.exists():
            target.unlink()
        try:
            self.repo.index.remove(path)
        except (KeyError, pygit2.GitError):
            pass
        self.repo.index.write()
        tree = self.repo.index.write_tree()
        parents = [self.repo.head.target]
        return self.repo.create_commit(
            "HEAD", self.signature, self.signature, message, tree, parents
        )

    def create_branch(self, name: str, at: pygit2.Oid | None = None) -> None:
        commit = self.repo[at] if at is not None else self.repo.head.peel(pygit2.Commit)
        self.repo.branches.local.create(name, commit)

    def checkout(self, name: str) -> None:
        ref = self.repo.lookup_reference(f"refs/heads/{name}")
        self.repo.checkout(ref, strategy=pygit2.GIT_CHECKOUT_FORCE)
        self.repo.set_head(ref.name)


@pytest.fixture
def branch_builder(tmp_git_repo: pygit2.Repository) -> BranchBuilder:
    """Return a :class:`BranchBuilder` bound to the temp repo."""
    return BranchBuilder(tmp_git_repo)
