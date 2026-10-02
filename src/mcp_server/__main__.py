"""Logic2Board MCP Server module entry point for python -m src.mcp_server."""

import asyncio

from src.mcp_server.server import main

if __name__ == "__main__":
    asyncio.run(main())
