"""The six read-only tools, plus the dispatcher used by the agent loop."""

from __future__ import annotations

from typing import Any

from ..errors import RepoAuditError
from ..models import ToolResult
from ..snapshot import Snapshot
from .base import TOOL_SCHEMAS, TOOL_SPECS, fail, ok
from .file_metadata import file_metadata
from .git_info import git_info
from .list_tree import list_tree
from .read_file import read_file
from .search import search
from .submit_findings import submit_findings

__all__ = [
    "TOOL_SCHEMAS",
    "TOOL_SPECS",
    "file_metadata",
    "git_info",
    "list_tree",
    "ok",
    "read_file",
    "run_tool",
    "search",
    "submit_findings",
]

_HANDLERS = {
    "list_tree": list_tree,
    "read_file": read_file,
    "search": search,
    "file_metadata": file_metadata,
    "git_info": git_info,
    "submit_findings": submit_findings,
}


def run_tool(snapshot: Snapshot, name: str, arguments: dict[str, Any] | None = None) -> ToolResult:
    """Execute one tool call. Expected failures become ``ok=False`` results.

    Nothing here ever raises for bad agent input: the loop must keep the trace
    readable and never crash because the model sent a bad path or argument.
    """
    handler = _HANDLERS.get(name)
    if handler is None:
        return fail(name, f"unknown tool: {name}")

    try:
        return handler(snapshot, **(arguments or {}))
    except FileNotFoundError as exc:
        return fail(name, f"file not found: {exc}")
    except RepoAuditError as exc:
        return fail(name, str(exc))
    except TypeError as exc:
        return fail(name, f"invalid arguments: {exc}")
    except ValueError as exc:
        return fail(name, str(exc))
