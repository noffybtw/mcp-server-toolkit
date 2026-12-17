"""Fake `claude` for the end-to-end live test: reads the MCP config like the CLI would, starts the
tasks server over stdio with the SDK client, lets the scripted model act, prints an envelope."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters

sys.path.insert(0, str(Path(__file__).parent))
from fake_model import RAW_EMAIL, act, envelope  # noqa: E402


async def main(argv: list[str]) -> int:
    config = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    assert "--strict-mcp-config" in argv and argv[argv.index("--model") + 1]
    assert argv[argv.index("--tools") + 1] == "" and "--restricted" in argv
    spec = config["mcpServers"]["tasks"]
    prompt = sys.stdin.read()
    marker = Path(os.environ["FAKE_CLAUDE_STATE"])
    missed = os.environ.get("FAKE_CLAUDE_MISS_STEP", "\0") in prompt and not marker.exists()
    params = StdioServerParameters(command=spec["command"], args=spec["args"], env=spec["env"])
    async with Client(params, mode="legacy") as client:
        if missed:  # reaches the server but does the wrong thing
            marker.write_text("missed once")
            await client.call_tool("get_task", {"task_id": 999})
            print(envelope("I did nothing."))
            return 0

        async def call(name, args):
            result = await client.call_tool(name, args)
            return result.structured_content or json.loads(result.content[0].text)

        answer = await act(prompt, call)
    print(envelope(answer, extra=f"(account {RAW_EMAIL}, cwd {os.getcwd()})"))
    return 0


if __name__ == "__main__":
    sys.exit(anyio.run(main, sys.argv))
