"""Tool envelope and the JSON specs the agent loop will expose to the model."""

from __future__ import annotations

from typing import Any

from ..config import MAX_SEARCH_RESULTS, MAX_TREE_ENTRIES
from ..models import ToolResult


def ok(tool: str, data: dict[str, Any] | None = None, *, truncated: bool = False) -> ToolResult:
    return ToolResult(tool=tool, ok=True, data=data or {}, truncated=truncated)


def fail(tool: str, error: str) -> ToolResult:
    return ToolResult(tool=tool, ok=False, error=error)


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "list_tree",
        "description": (
            "List repository paths under an optional prefix, up to a depth. "
            "Use it first to see what exists before reading files."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string", "default": ""},
                "depth": {"type": "integer", "minimum": 1, "maximum": 4, "default": 2},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_TREE_ENTRIES,
                    "default": 200,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "read_file",
        "description": (
            "Read a text file and return numbered lines. Quote only the text, "
            "not the line numbers, when citing evidence."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start": {"type": "integer", "minimum": 1, "default": 1},
                "end": {"type": "integer", "minimum": 1},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search",
        "description": (
            "Search text files with a regular expression. Returns path, line number "
            "and a short preview per match."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "glob": {"type": "string", "description": "Optional path filter, e.g. '*.py'"},
                "ignore_case": {"type": "boolean", "default": False},
                "max_results": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_SEARCH_RESULTS,
                    "default": MAX_SEARCH_RESULTS,
                },
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "file_metadata",
        "description": (
            "Size, line count, SHA-256 and binary flag for one file. "
            "Use it to confirm a path is real before making a claim about it."
        ),
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "git_info",
        "description": "HEAD commit, commit date, branch and tracked file count.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "submit_findings",
        "description": (
            "Submit confirmed findings with evidence. Each finding needs a real path, "
            "a line range and a snippet copied from those lines. The server validates "
            "every finding and returns accepted and rejected entries with reasons."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "findings": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "category": {
                                "type": "string",
                                "enum": [
                                    "secrets",
                                    "ci",
                                    "tests",
                                    "lockfile",
                                    "docker",
                                    "license",
                                    "hygiene",
                                    "dependencies",
                                ],
                            },
                            "severity": {
                                "type": "string",
                                "enum": ["critical", "high", "medium", "low", "info"],
                            },
                            "title": {"type": "string"},
                            "path": {"type": "string"},
                            "line_start": {"type": "integer"},
                            "line_end": {"type": "integer"},
                            "snippet": {"type": "string"},
                            "recommendation": {"type": "string"},
                        },
                        "required": [
                            "category",
                            "severity",
                            "title",
                            "path",
                            "line_start",
                            "line_end",
                            "snippet",
                            "recommendation",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["findings"],
            "additionalProperties": False,
        },
    },
]

# The wire format the chat-completions API expects.
TOOL_SCHEMAS = [{"type": "function", "function": spec} for spec in TOOL_SPECS]
