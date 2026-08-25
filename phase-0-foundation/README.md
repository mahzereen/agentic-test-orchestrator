# Phase 0 — Foundation: Minimal MCP Server

**Goal for this phase:** build a local MCP server with exactly one tool (`get_code_diff`) and prove it works end-to-end with a small test harness. No agents, no Claude API, no test generation yet.

```
phase-0-foundation/
  server/
    mcp_server.py          # MCP entrypoint (stdio)
    tools/
      get_code_diff.py     # git diff logic
  test_harness/
    manual_test.py         # starts server + calls tools/list and tools/call
  requirements.txt
  README.md
```

---

## What is MCP?

MCP (Model Context Protocol) is a standard way for an AI app (the *host* / *client*) to talk to external capability providers (the *servers*). Instead of every tool inventing its own plugin format, MCP defines a shared vocabulary: discover tools, call them with typed arguments, and get structured results back. Think of it like USB for LLM tools — the client does not need to know how `git diff` works; it only needs to know that a server advertises a tool named `get_code_diff`. In this phase we speak MCP over **stdio**: the client starts our Python process and exchanges JSON-RPC messages on stdin/stdout.

---

## Prerequisites

- Python 3.10+
- `git` on your `PATH`
- Run commands from a clone of this repository (the tool diffs *this* repo)

---

## Setup

```bash
cd phase-0-foundation
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

---

## How to run the test harness

From `phase-0-foundation/` (with the venv activated):

```bash
python test_harness/manual_test.py
```

What it does:

1. Spawns `server/mcp_server.py` as a subprocess (stdio MCP transport)
2. Completes the MCP `initialize` handshake
3. Sends `tools/list` and prints the discovered tool catalog
4. Sends `tools/call` for `get_code_diff` with two refs and prints the result
5. Sends a second `tools/call` with an invalid ref to prove the error payload path

**ASSUMPTION:** this repository currently has a single commit, so the harness diffs Git's empty tree (`4b825dc642cb6eb9a060e54bf8d69288fbee4904`) against `HEAD` to get a real non-empty patch. After you have multiple commits, edit `BASE_REF` / `HEAD_REF` near the top of `test_harness/manual_test.py`.

---

## Example output (abbreviated)

```
Starting MCP server: .../python .../server/mcp_server.py
Server cwd (git repo): .../agentic-test-orchestrator
Diff refs: 4b825dc642cb6eb9a060e54bf8d69288fbee4904 ... HEAD

========================================================================
1) initialize result (server identity + capabilities)
========================================================================
{
  "protocolVersion": "2025-11-25",
  "capabilities": { "tools": { "listChanged": false } },
  "serverInfo": { "name": "phase-0-code-diff", "version": "1.28.1" }
}

========================================================================
2) tools/list response — discoverable tools
========================================================================
[
  {
    "name": "get_code_diff",
    "description": "Compare two git refs and return a unified diff plus a file-level summary.",
    "inputSchema": {
      "type": "object",
      "properties": {
        "base_ref": { "type": "string", ... },
        "head_ref": { "type": "string", ... }
      },
      "required": ["base_ref", "head_ref"]
    }
  }
]

✓ get_code_diff is discoverable via tools/list

========================================================================
3) tools/call response — get_code_diff result
========================================================================
{
  "ok": true,
  "base_ref": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
  "head_ref": "HEAD",
  "unified_diff": "diff --git a/.gitignore b/.gitignore\n...",
  "files": [
    { "path": ".gitignore", "lines_added": 218, "lines_removed": 0, "is_binary": false },
    { "path": "LICENSE", "lines_added": 21, "lines_removed": 0, "is_binary": false },
    { "path": "README.md", "lines_added": 2, "lines_removed": 0, "is_binary": false }
  ],
  "totals": { "files_changed": 3, "lines_added": 241, "lines_removed": 0 },
  "has_changes": true
}

✓ get_code_diff succeeded
  files_changed=3  lines_added=241  lines_removed=0
```

*(Exact protocol version / capability fields may vary slightly with the installed `mcp` SDK version.)*

---

## Tool contract: `get_code_diff`

| Input | Type | Meaning |
|-------|------|---------|
| `base_ref` | string | Starting git ref (SHA, branch, tag, or tree-ish) |
| `head_ref` | string | Ending git ref |

**Success payload** (`ok: true`): `unified_diff` (string), `files[]` with per-file add/remove counts (binary files marked `is_binary: true` with null counts), and `totals`.

**Error payload** (`ok: false`): `error` code such as `invalid_base_ref` / `invalid_head_ref` / `git_diff_failed`, plus a `detail` string.

---

## Assumptions flagged for confirmation

1. **SDK:** stable official `mcp` Python SDK **v1.x** via `FastMCP` (not the v2 pre-release).
2. **Repo path:** the server runs `git` in its process cwd; the harness sets that cwd to the repository root.
3. **Demo refs:** empty tree → `HEAD` until the repo has 2+ commits.
4. **No agents yet:** this phase stops at "tool is discoverable and callable."

---

## What's next (Phase 1 — not built yet)

Wire an agent that *calls* `get_code_diff` as part of a test-orchestration loop. Phase 0 intentionally contains zero agent / LLM logic.
