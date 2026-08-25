"""
Phase 0 MCP server — stdio transport, one tool.

HOW TO RUN (normally you do NOT run this by hand):
  An MCP *client* (Claude Desktop, Cursor, or our test harness) starts this
  file as a subprocess and talks to it over stdin/stdout using JSON-RPC.

  Manual start for debugging only:
      python server/mcp_server.py

WHY stdio (not HTTP/SSE) for Phase 0:
  Local, zero-config, easy to attach a debugger. The client owns the process
  lifetime — when the client exits, the server exits. Perfect for learning.

ASSUMPTION (confirm if you disagree):
  We use the stable official `mcp` Python SDK v1.x (`mcp.server.fastmcp.FastMCP`).
  v2 of the SDK is still pre-release; pinning `<2` keeps installs reproducible.
"""

from mcp.server.fastmcp import FastMCP

from tools.get_code_diff import get_code_diff as _get_code_diff_impl

# FastMCP is the high-level helper in the official SDK.
# It turns decorated Python functions into MCP tools (JSON Schema inferred
# from type hints + docstrings) and handles the protocol handshake for us.
mcp = FastMCP(
    "phase-0-code-diff",
    # Short description shows up in some MCP host UIs when browsing servers.
    instructions=(
        "Phase 0 foundation server for the Multi-Agent AI Test Orchestrator. "
        "Exposes get_code_diff so clients can inspect git changes between two refs."
    ),
)


@mcp.tool()
def get_code_diff(base_ref: str, head_ref: str) -> dict:
    """Compare two git refs and return a unified diff plus a file-level summary.

    Args:
        base_ref: Starting git ref (commit SHA, branch name, tag, etc.).
        head_ref: Ending git ref to compare against base_ref.

    Returns:
        A dict with the unified diff string and structured per-file stats.
        On failure, returns ok=False with an error code and detail message.
    """
    # WHY thin wrapper around the impl:
    #   FastMCP discovers tools from this decorated function (name, schema,
    #   docstring). Keeping the real logic in tools/get_code_diff.py means we
    #   can import and test it without spinning up MCP.
    return _get_code_diff_impl(base_ref=base_ref, head_ref=head_ref)


if __name__ == "__main__":
    # transport="stdio" is the default, but we set it explicitly so readers
    # see which transport Phase 0 uses without hunting through SDK docs.
    # The process then blocks, reading JSON-RPC messages from stdin and
    # writing responses to stdout — that is the entire MCP server loop.
    mcp.run(transport="stdio")
