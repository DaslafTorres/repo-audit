"""Typed failures. Tools never raise raw exceptions to the agent loop."""

from __future__ import annotations


class RepoAuditError(Exception):
    """Base class for expected, user-facing failures."""


class PathEscapeError(RepoAuditError):
    """A path tried to leave the snapshot root or was not a regular file."""


class BinaryFileError(RepoAuditError):
    """The file looks binary and cannot be read as text."""


class FileTooLargeError(RepoAuditError):
    """The file exceeds the per-file read limit."""


class SnapshotLimitError(RepoAuditError):
    """The repository exceeds the file-count or total-size limits."""


class CloneRejectedError(RepoAuditError):
    """The repository URL is not an allowed public GitHub URL."""


class CloneError(RepoAuditError):
    """git clone failed, timed out, or produced an unusable snapshot."""
