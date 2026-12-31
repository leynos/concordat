"""Data structures and shared constants for persistence workflow."""

from __future__ import annotations

import dataclasses
import typing as typ

from ruamel.yaml import YAML

from concordat.errors import ConcordatError

if typ.TYPE_CHECKING:
    import datetime as dt
    from pathlib import Path

    import pygit2

    from concordat.estate import EstateRecord

PERSISTENCE_SCHEMA_VERSION = 1
DEFAULT_KEY_FILENAME = "terraform.tfstate"
MANIFEST_FILENAME = "backend/persistence.yaml"
BACKEND_DIRNAME = "backend"
PERSISTENCE_CHECK_SUFFIX = "concordat-tfstate-check"

_yaml = YAML(typ="safe")
_yaml.version = (1, 2)
_yaml.default_flow_style = False


class PersistenceError(ConcordatError):
    """Raised when persisting remote state configuration fails."""


class PersistenceWorkspaceDirtyError(PersistenceError):
    """Raised when the cached estate workspace contains uncommitted changes."""

    def __init__(self, alias: str, dirty_paths: list[str]) -> None:
        """Initialise with the estate alias and list of dirty paths."""
        self.alias = alias
        self.dirty_paths = sorted(dirty_paths)
        formatted = ", ".join(self.dirty_paths)
        super().__init__(
            f"Estate cache for {alias!r} has uncommitted changes: {formatted}"
        )


class S3Client(typ.Protocol):
    """Protocol capturing the minimal S3 operations needed for persistence."""

    def get_bucket_versioning(self, **kwargs: object) -> dict[str, typ.Any]:
        """Return bucket versioning status."""

    def put_object(self, **kwargs: object) -> dict[str, typ.Any]:
        """Write an object to the bucket."""

    def delete_object(self, **kwargs: object) -> dict[str, typ.Any]:
        """Delete an object from the bucket."""


@dataclasses.dataclass(frozen=True, slots=True)
class PersistenceDescriptor:
    """Machine-readable manifest describing the remote state backend."""

    schema_version: int
    enabled: bool
    bucket: str
    key_prefix: str
    key_suffix: str
    region: str
    endpoint: str
    backend_config_path: str
    notification_topic: str | None = None

    @classmethod
    def from_yaml(cls, path: Path) -> PersistenceDescriptor | None:
        """Load the descriptor from disk if present."""
        if not path.exists():
            return None
        loaded = _yaml.load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise PersistenceError(  # ruff: ignore[raise-exception-with-message]  # Domain error provides operator remediation.
                f"Invalid persistence manifest at {path}"
            )
        schema_version = int(loaded.get("schema_version", 0))
        if schema_version > PERSISTENCE_SCHEMA_VERSION:
            raise PersistenceError(  # ruff: ignore[raise-exception-with-message]  # Domain error provides operator remediation.
                "Unsupported persistence manifest "
                f"schema_version={schema_version} at {path}; maximum supported "
                f"schema_version is {PERSISTENCE_SCHEMA_VERSION}"
            )
        enabled = bool(loaded.get("enabled", False))
        bucket = str(loaded.get("bucket", "")).strip()
        key_prefix = str(loaded.get("key_prefix", "")).strip()
        key_suffix = (
            str(loaded.get("key_suffix", DEFAULT_KEY_FILENAME)).strip()
            or DEFAULT_KEY_FILENAME
        )
        region = str(loaded.get("region", "")).strip()
        endpoint = str(loaded.get("endpoint", "")).strip()
        backend_path = str(loaded.get("backend_config_path", "")).strip()
        notification_topic = loaded.get("notification_topic")
        return cls(
            schema_version=schema_version,
            enabled=enabled,
            bucket=bucket,
            key_prefix=key_prefix,
            key_suffix=key_suffix,
            region=region,
            endpoint=endpoint,
            backend_config_path=backend_path,
            notification_topic=(
                str(notification_topic) if notification_topic is not None else None
            ),
        )

    def to_dict(self) -> dict[str, typ.Any]:
        """Serialise the descriptor to a YAML-friendly mapping."""
        payload: dict[str, typ.Any] = {
            "schema_version": self.schema_version,
            "enabled": self.enabled,
            "bucket": self.bucket,
            "key_prefix": self.key_prefix,
            "key_suffix": self.key_suffix,
            "region": self.region,
            "endpoint": self.endpoint,
            "backend_config_path": self.backend_config_path,
        }
        if self.notification_topic is not None:
            payload["notification_topic"] = self.notification_topic
        return payload


@dataclasses.dataclass(frozen=True, slots=True)
class PersistenceResult:
    """Outcome of running the persistence workflow."""

    backend_path: Path
    manifest_path: Path
    branch: str | None
    pr_url: str | None
    updated: bool
    message: str

    def render(self) -> str:
        """Return a short human readable summary."""
        action = "updated" if self.updated else "unchanged"
        parts = [f"{action} {self.backend_path} and {self.manifest_path}"]
        if self.message:
            parts.append(self.message)
        if self.pr_url:
            parts.append(f"PR: {self.pr_url}")
        elif self.branch:
            parts.append(f"branch: {self.branch}")
        return "; ".join(parts)


@dataclasses.dataclass(frozen=True, slots=True)
class PersistenceFiles:
    """Backend and manifest file contents to persist."""

    backend_path: Path
    backend_contents: str
    manifest_path: Path
    manifest_contents: dict[str, typ.Any]


@dataclasses.dataclass(frozen=True, slots=True)
class PersistenceOptions:
    """Optional configuration and callbacks for persistence workflow."""

    force: bool = False
    github_token: str | None = None
    input_func: typ.Callable[[str], str] | None = None
    s3_client_factory: typ.Callable[[str, str], S3Client] | None = None
    pr_opener: typ.Callable[..., str | None] | None = None
    fmt_runner: typ.Callable[[Path], None] | None = None
    timestamp_factory: typ.Callable[[], dt.datetime] | None = None
    allow_insecure_endpoint: bool = False
    bucket: str | None = None
    region: str | None = None
    endpoint: str | None = None
    key_prefix: str | None = None
    key_suffix: str | None = None
    no_input: bool = False


@dataclasses.dataclass(frozen=True, slots=True)
class PullRequestContext:
    """Context for opening a pull request."""

    record: EstateRecord
    branch_name: str
    descriptor: PersistenceDescriptor
    key_suffix: str
    github_token: str | None = None
    pr_opener: typ.Callable[..., str | None] | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class PersistencePaths:
    """Resolved paths for manifest and backend files."""

    manifest_path: Path
    backend_path: Path


@dataclasses.dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Working directory and repository for persistence operations."""

    workdir: Path
    repository: pygit2.Repository


@dataclasses.dataclass(frozen=True, slots=True)
class FinalizationContext:
    """Data needed to finalize persistence results and PR creation."""

    record: EstateRecord
    branch_name: str
    descriptor: PersistenceDescriptor
    key_suffix: str
    github_token: str | None
    opts: PersistenceOptions
