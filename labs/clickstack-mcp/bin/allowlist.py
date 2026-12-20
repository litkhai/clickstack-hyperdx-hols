#!/usr/bin/env python3
"""Print a Claude Code permissions block that allows the read-only ClickStack MCP tools and denies
the rest, from the server's own tool annotations (tools/list). The MCP server name is the one you
gave `claude mcp add` (default here: clickstack). Review it before you paste it into settings."""
import json, sys
import hdx, mcp
name = sys.argv[1] if len(sys.argv) > 1 else "clickstack"
env = hdx.load_env()
m = mcp.Mcp(f"http://localhost:{env['MCPLAB_API_PORT']}/mcp", env["MCPLAB_PERSONAL_KEY"])
tools = m.raw("tools/list")[1]["result"]["tools"]
ro = sorted(t["name"] for t in tools if t["annotations"].get("readOnlyHint"))
rw = sorted(t["name"] for t in tools if not t["annotations"].get("readOnlyHint"))
print(json.dumps({"permissions": {"allow": [f"mcp__{name}__{t}" for t in ro],
                                  "deny": [f"mcp__{name}__{t}" for t in rw]}}, indent=2))
