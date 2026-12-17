"""ToolServer: registers declared tools and serves them through the SDK's low-level `Server`.

Every call goes the same way: validate the arguments, apply the policy, run the handler, check the
result against the output model, and map any failure to a user-fixable or internal error result.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .errors import (
    InternalError,
    Redactor,
    ToolFailure,
    UserError,
    describe_exception,
    error_text,
    new_ref,
)
from .lint import lint_tool
from .policy import check_declaration, enforce
from .validation import ToolInput, ToolOutput, input_schema, output_schema, validate_arguments

TOOL_NAME = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
log = logging.getLogger("mcp_toolkit")


class PoisonedToolError(ValueError):
    """A tool whose metadata fails the tool-poisoning lint."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[ToolInput]
    output_model: type[ToolOutput]
    handler: Callable[[Any], Any]
    read_only: bool
    destructive: bool
    title: str | None = None

    def to_mcp(self, open_world: bool) -> types.Tool:
        return types.Tool(
            name=self.name,
            title=self.title,
            description=self.description,
            input_schema=input_schema(self.input_model),
            output_schema=output_schema(self.output_model),
            annotations=types.ToolAnnotations(
                title=self.title,
                read_only_hint=self.read_only,
                destructive_hint=self.destructive,
                open_world_hint=open_world,
            ),
        )


class ToolServer:
    def __init__(
        self,
        name: str,
        *,
        version: str,
        instructions: str | None = None,
        open_world: bool = False,
        redact: Redactor | None = None,
        audit_path: Path | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.instructions = instructions
        self.open_world = open_world
        self.redact = redact or Redactor()
        self.audit_path = audit_path
        self._specs: dict[str, ToolSpec] = {}
        self._tools: dict[str, types.Tool] = {}
        self._lowlevel: Server[Any] | None = None

    # registration -----------------------------------------------------------------------------
    def add(self, spec: ToolSpec) -> None:
        if not TOOL_NAME.match(spec.name):
            raise ValueError(f"tool name {spec.name!r} breaks the MCP tool-name rule")
        if spec.name in self._specs:
            raise ValueError(f"tool {spec.name} is registered twice")
        if not spec.description.strip():
            raise ValueError(f"tool {spec.name} has no description")
        check_declaration(spec.name, spec.read_only, spec.destructive, spec.input_model)
        tool = spec.to_mcp(self.open_world)
        findings = lint_tool(tool)
        if findings:
            rules = ", ".join(sorted({f"{f.where}: {f.rule}" for f in findings}))
            raise PoisonedToolError(f"tool {spec.name} fails the description lint ({rules})")
        self._specs[spec.name] = spec
        self._tools[spec.name] = tool

    def tool(
        self,
        *,
        name: str,
        description: str,
        input: type[ToolInput],
        output: type[ToolOutput],
        read_only: bool,
        destructive: bool,
        title: str | None = None,
    ) -> Callable[[Callable[[Any], Any]], Callable[[Any], Any]]:
        def deco(fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
            self.add(ToolSpec(name, description, input, output, fn, read_only, destructive, title))
            return fn

        return deco

    def tools(self) -> list[types.Tool]:
        return list(self._tools.values())

    def spec(self, name: str) -> ToolSpec:
        return self._specs[name]

    # calls ------------------------------------------------------------------------------------
    async def call(self, name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
        spec = self._specs.get(name)
        try:
            if spec is None:
                raise UserError(
                    "unknown_tool", "No tool with that name; tools/list shows the tools."
                )
            args = validate_arguments(spec.input_model, arguments)
            enforce(spec.name, spec.destructive, args)
            out = spec.handler(args)
            if inspect.isawaitable(out):
                out = await out
            if not isinstance(out, spec.output_model):
                out = spec.output_model.model_validate(out)
            data = out.model_dump(mode="json")
        except ToolFailure as failure:
            if isinstance(failure, InternalError):
                log.error("tool %s: internal error %s", name, failure.details.get("ref"))
            else:
                log.info("tool %s refused: %s", spec.name if spec else "?", failure.code)
            self._audit(name if spec else "?", failure.code)
            return self._error(failure)
        except Exception as exc:
            ref = new_ref()
            log.error(
                "tool %s: internal error %s\n%s", name, ref, describe_exception(exc, self.redact)
            )
            self._audit(name, "internal_error")
            return self._error(InternalError(ref))
        self._audit(name, "ok")
        text = json.dumps(data, ensure_ascii=False)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], structured_content=data
        )

    def _error(self, failure: ToolFailure) -> types.CallToolResult:
        text = self.redact(error_text(failure))
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], is_error=True
        )

    def _audit(self, tool: str, outcome: str) -> None:
        if self.audit_path is None:
            return
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tool": tool, "outcome": outcome}) + "\n")

    # serving ----------------------------------------------------------------------------------
    @property
    def lowlevel(self) -> Server[Any]:
        if self._lowlevel is None:

            async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
                return types.ListToolsResult(tools=self.tools())

            async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> Any:
                return await self.call(params.name, params.arguments)

            def schema_of(name: str) -> dict[str, Any] | None:
                tool = self._tools.get(name)
                return None if tool is None else tool.input_schema

            self._lowlevel = Server(
                self.name,
                version=self.version,
                instructions=self.instructions,
                get_tool_input_schema=schema_of,
                on_list_tools=on_list_tools,
                on_call_tool=on_call_tool,
            )
        return self._lowlevel

    async def serve_stdio(self) -> None:
        server = self.lowlevel
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    def run_stdio(self) -> None:
        anyio.run(self.serve_stdio)
