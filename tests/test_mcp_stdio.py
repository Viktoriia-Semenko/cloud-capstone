"""Protocol-level smoke test; install requirements-mcp.txt to run locally."""
import asyncio
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_stdio_discovery_and_permission_denial():
    async def scenario():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "capstone_mcp.server"],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                 "CAPSTONE_MCP_TABLES": "m4_mcp_demo", "CAPSTONE_MCP_SCOPES": "EXISTS,READ",
                 "CAPSTONE_MCP_URL": "http://127.0.0.1:8080"},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert set(tools) == {"EXISTS", "CREATE", "READ", "DELETE"}
                assert set(tools["CREATE"].inputSchema["required"]) == {"table", "key", "value"}
                assert tools["DELETE"].annotations.destructiveHint is True
                result = await session.call_tool("DELETE", {"table": "m4_mcp_demo", "key": "demo"})
                assert result.isError
                assert "permission_denied" in str(result.content)
                result = await session.call_tool("READ", {"table": "other", "key": "demo"})
                assert result.isError
                assert "permission_denied" in str(result.content)
    asyncio.run(asyncio.wait_for(scenario(), timeout=30))
