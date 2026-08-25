"""
Phase 0 manual test harness — NOT part of the MCP server.

WHAT THIS DOES:
  1. Starts mcp_server.py as a subprocess (stdio transport).
  2. Speaks the MCP protocol to it via the official Python client SDK.
  3. Sends tools/list  → proves get_code_diff is discoverable.
  4. Sends tools/call  → runs get_code_diff against two real refs in this repo.

WHY use the official ClientSession instead of hand-rolling JSON-RPC bytes:
  MCP requires an initialize handshake before tools/list or tools/call.
  ClientSession handles framing, request IDs, and that handshake so we can
  focus on *seeing* the request/response shapes. The walkthrough in the
  README maps each ClientSession call onto the underlying JSON-RPC messages.

ASSUMPTION (confirm if you disagree):
  This repo currently has a single commit. To produce a non-empty diff we
  compare Git's well-known empty tree SHA against HEAD. Once you have 2+
  commits, change BASE_REF / HEAD_REF below to any two real refs.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# --- Paths -----------------------------------------------------------------
# Resolve paths relative to this file so the harness works no matter which
# directory you launch it from.
PHASE0_ROOT = Path(__file__).resolve().parent.parent
SERVER_SCRIPT = PHASE0_ROOT / "server" / "mcp_server.py"

# Repo root = parent of phase-0-foundation/. The server's git commands run
# with cwd=REPO_ROOT so `git diff` sees the real history.
REPO_ROOT = PHASE0_ROOT.parent

# --- Refs under test -------------------------------------------------------
# Git's empty tree object — always exists, represents "no files".
# Full SHA: 4b825dc642cb6eb9a060e54bf8d69288fbee4904
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
BASE_REF = EMPTY_TREE
HEAD_REF = "HEAD"


def _pretty(label: str, payload: object) -> None:
    """Print a labeled JSON blob so protocol shapes are easy to inspect."""
    print("\n" + "=" * 72)
    print(label)
    print("=" * 72)
    print(json.dumps(payload, indent=2, default=str))


def _tool_result_body(call_result: object) -> object:
    """Prefer structuredContent; otherwise parse the first text content block."""
    structured = getattr(call_result, "structuredContent", None)
    if structured is not None:
        return structured

    content = getattr(call_result, "content", None) or []
    if content:
        text = getattr(content[0], "text", None)
        try:
            return json.loads(text) if text else text
        except json.JSONDecodeError:
            return text
    return None


async def run_harness() -> None:
    if not SERVER_SCRIPT.is_file():
        raise FileNotFoundError(f"MCP server not found at {SERVER_SCRIPT}")

    # StdioServerParameters tells the client HOW to spawn our server.
    # WHY python from sys.executable:
    #   Guarantees the subprocess uses the same venv/interpreter that has
    #   the `mcp` package installed (the one running this harness).
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        # cwd is the working directory of the *server* process — critical
        # because get_code_diff shells out to git with no explicit -C path.
        cwd=str(REPO_ROOT),
    )

    # flush=True so these lines appear before the server's stderr chatter
    # when stdout is fully buffered (e.g. pipes / some IDE runners).
    print(f"Starting MCP server: {sys.executable} {SERVER_SCRIPT}", flush=True)
    print(f"Server cwd (git repo): {REPO_ROOT}", flush=True)
    print(f"Diff refs: {BASE_REF} ... {HEAD_REF}", flush=True)

    # stdio_client:
    #   - spawns the server subprocess
    #   - wires our write stream → server stdin
    #   - wires server stdout → our read stream
    #   - on exit, terminates the subprocess
    async with stdio_client(server_params) as (read_stream, write_stream):
        # ClientSession is the MCP client. It owns JSON-RPC request IDs and
        # the initialize → initialized handshake required by the spec.
        async with ClientSession(read_stream, write_stream) as session:
            # --- Step A: initialize ---------------------------------------
            # Under the hood this sends:
            #   {"jsonrpc":"2.0","id":1,"method":"initialize",
            #    "params":{"protocolVersion":"...","capabilities":{},
            #              "clientInfo":{"name":"...","version":"..."}}}
            # Server replies with its protocolVersion, capabilities, serverInfo.
            # Client then sends a notification (no id / no response expected):
            #   {"jsonrpc":"2.0","method":"notifications/initialized"}
            init_result = await session.initialize()
            _pretty(
                "1) initialize result (server identity + capabilities)",
                init_result.model_dump()
                if hasattr(init_result, "model_dump")
                else init_result,
            )

            # --- Step B: tools/list ---------------------------------------
            # Under the hood:
            #   {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
            # Server replies with the tool catalog (name, description, inputSchema).
            tools_result = await session.list_tools()
            tools_payload = [
                {
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": t.inputSchema,
                }
                for t in tools_result.tools
            ]
            _pretty("2) tools/list response — discoverable tools", tools_payload)

            tool_names = {t.name for t in tools_result.tools}
            if "get_code_diff" not in tool_names:
                raise RuntimeError(
                    f"Expected tool get_code_diff, found: {sorted(tool_names)}"
                )
            print("\n✓ get_code_diff is discoverable via tools/list")

            # --- Step C: tools/call (happy path) --------------------------
            # Under the hood:
            #   {"jsonrpc":"2.0","id":3,"method":"tools/call",
            #    "params":{"name":"get_code_diff",
            #              "arguments":{"base_ref":"...","head_ref":"..."}}}
            # Server runs the Python function and replies with content blocks
            # (and optionally structuredContent).
            call_result = await session.call_tool(
                "get_code_diff",
                arguments={"base_ref": BASE_REF, "head_ref": HEAD_REF},
            )
            result_body = _tool_result_body(call_result)
            _pretty("3) tools/call response — get_code_diff result", result_body)

            # Compact human summary so you don't have to dig through the JSON.
            if isinstance(result_body, dict) and result_body.get("ok"):
                totals = result_body.get("totals", {})
                print("\n✓ get_code_diff succeeded")
                print(
                    f"  files_changed={totals.get('files_changed')}  "
                    f"lines_added={totals.get('lines_added')}  "
                    f"lines_removed={totals.get('lines_removed')}"
                )
                # Show only the first ~40 lines of the patch so stdout stays readable.
                diff = result_body.get("unified_diff") or ""
                preview_lines = diff.splitlines()[:40]
                print("\n--- unified_diff preview (first 40 lines) ---")
                print("\n".join(preview_lines) if preview_lines else "(empty diff)")
                if len(diff.splitlines()) > 40:
                    print("... [truncated]")
            elif isinstance(result_body, dict):
                print("\n✗ get_code_diff returned an error payload:")
                print(f"  error={result_body.get('error')}")
                print(f"  detail={result_body.get('detail')}")
                raise SystemExit(1)
            else:
                print("\n? Unexpected tools/call shape; see JSON above.")
                raise SystemExit(1)

            # --- Step D: tools/call (invalid ref → error payload) ---------
            # Proves the MCP path returns our structured ok=false contract,
            # not just the happy path.
            error_result = await session.call_tool(
                "get_code_diff",
                arguments={
                    "base_ref": "definitely-not-a-real-ref",
                    "head_ref": HEAD_REF,
                },
            )
            error_body = _tool_result_body(error_result)
            _pretty(
                "4) tools/call response — invalid ref (expect ok=false)",
                error_body,
            )

            if (
                isinstance(error_body, dict)
                and error_body.get("ok") is False
                and error_body.get("error") == "invalid_base_ref"
            ):
                print("\n✓ get_code_diff error path works (invalid_base_ref)")
            else:
                print("\n✗ expected ok=false with error=invalid_base_ref")
                raise SystemExit(1)


def main() -> None:
    asyncio.run(run_harness())


if __name__ == "__main__":
    main()
