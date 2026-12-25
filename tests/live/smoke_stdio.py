import asyncio, json, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    p = StdioServerParameters(command=sys.executable, args=["-m", "sw_aero_mcp.server"])
    async with stdio_client(p) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        print(len((await s.list_tools()).tools), "tools")
        for name, args in (("airfoil_info", {"airfoil": "4412", "chord_mm": 200, "n_points": 20}),
                           ("list_configurations", {}), ("list_materials", {"search": "7075", "limit": 1}),
                           ("list_appearances", {"search": "carbon", "limit": 1}),
                           ("list_mates", {}), ("inspect_surface", {})):
            res = await s.call_tool(name, args)
            d = json.loads(res.content[0].text); d.pop("coordinates", None); print(name, d)
asyncio.run(main())
