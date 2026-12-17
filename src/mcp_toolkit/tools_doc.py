"""docs/TOOLS.md, generated from the tool schemas of both servers."""

from __future__ import annotations

import json
from typing import Any

import mcp_types as types

from .servers.tasks.server import build_tasks_server
from .servers.todoist.server import build_todoist_server

HEADER = (
    "# Tools\n\n"
    "Generated from the tool schemas by `python -m mcp_toolkit tools-doc --write`; "
    "a test fails when this file is stale.\n"
)


def _type(schema: dict[str, Any]) -> str:
    if "anyOf" in schema:
        return " or ".join(_type(s) for s in schema["anyOf"])
    if "enum" in schema:
        return " / ".join(json.dumps(v) for v in schema["enum"])
    if schema.get("type") == "array":
        return f"array of {_type(schema.get('items', {}))}"
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    return str(schema.get("type", "any"))


def _limits(schema: dict[str, Any]) -> str:
    keys = ("minLength", "maxLength", "minimum", "maximum", "pattern")
    parts = [f"{k} {schema[k]}" for k in keys if k in schema]
    for sub in schema.get("anyOf", []):
        parts += [f"{k} {sub[k]}" for k in keys if k in sub]
    return ", ".join(f"`{p}`" for p in parts)


def tool_section(tool: types.Tool) -> str:
    ann = tool.annotations
    assert ann is not None
    lines = [
        f"### `{tool.name}`",
        "",
        tool.description or "",
        "",
        f"Read-only: {'yes' if ann.read_only_hint else 'no'}. "
        f"Destructive: {'yes' if ann.destructive_hint else 'no'}.",
        "",
        "| Input | Type | Required | Default | Limits | Description |",
        "|---|---|---|---|---|---|",
    ]
    schema = tool.input_schema
    required = set(schema.get("required", []))
    for name, sub in schema.get("properties", {}).items():
        default = json.dumps(sub["default"]) if "default" in sub else ""
        lines.append(
            f"| `{name}` | {_type(sub)} | {'yes' if name in required else 'no'} | {default} | "
            f"{_limits(sub)} | {sub.get('description', '')} |"
        )
    lines += [
        "",
        "Output schema:",
        "",
        "```json",
        json.dumps(tool.output_schema, indent=2, sort_keys=True),
        "```",
        "",
    ]
    return "\n".join(lines)


def render() -> str:
    servers = [build_tasks_server(":memory:"), build_todoist_server(environ={})]
    parts = [HEADER]
    for srv in servers:
        parts.append(f"## Server `{srv.name}`\n\n{srv.instructions}\n")
        parts += [tool_section(t) for t in srv.tools()]
    return "\n".join(parts)
