"""Start the installed server over stdio, as a client does, and list its tools. No SolidWorks needed."""

import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> int:
    server = StdioServerParameters(command=sys.executable, args=["-m", "sw_aero_mcp.server"])
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        info = await session.call_tool("airfoil_info", {"airfoil": "2412", "chord_mm": 200})
    print(len(tools), "tools; airfoil_info", "failed" if info.isError else "works")
    return 0 if len(tools) >= 208 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
