"""
get_code_diff — Phase 0 MCP tool implementation.

WHY this lives in its own module (not inside mcp_server.py):
  The MCP server file should only wire tools up and start the transport.
  The actual git/diff logic is plain Python we can unit-test later without
  needing to speak the MCP protocol.

ASSUMPTION (confirm if you disagree):
  We run `git` against the current working directory of the MCP server
  process (typically the repo root when you start the server from there).
  Callers pass git refs (SHAs or branch names); they do not pass a repo path.
"""

from __future__ import annotations

import subprocess
from typing import Any


def get_code_diff(base_ref: str, head_ref: str) -> dict[str, Any]:
    """Return a unified diff plus a per-file summary between two git refs.

    Args:
        base_ref: The "before" side (e.g. "main", "abc1234").
        head_ref: The "after" side (e.g. "feature-branch", "HEAD").

    Returns:
        A JSON-serializable dict with either:
          - ok=True, unified_diff, files[], totals{}
          - ok=False, error, detail  (invalid refs, not a git repo, etc.)

    WHY return a dict instead of a bare string:
      MCP tools can return structured data. A summary (files + line counts)
      is what an agent will reason over; the raw unified diff is there when
      something needs the full patch text. Keeping both in one payload
      avoids a second tool call.
    """
    # --- 1) Validate that both refs resolve as tree-ishes -------------------
    # WHY check refs separately before `git diff`:
    #   `git diff bad good` often exits 0 with empty output even when a ref
    #   is nonsense, which looks identical to "no changes". Resolving each
    #   ref first gives a clear error message instead of a silent empty diff.
    #
    # WHY ^{tree} instead of ^{commit}:
    #   `git diff` accepts any tree-ish (commit, tag, or bare tree). Requiring
    #   a commit would reject valid cases like Git's empty tree SHA, which is
    #   useful when a repo only has one commit and you still want a real diff.
    #   ASSUMPTION: callers pass commit SHAs / branch names most of the time;
    #   tree SHAs are allowed as a convenience for demos.
    base_check = _run_git(["rev-parse", "--verify", f"{base_ref}^{{tree}}"])
    if base_check["returncode"] != 0:
        return {
            "ok": False,
            "error": "invalid_base_ref",
            "detail": f"Could not resolve base_ref={base_ref!r}: {base_check['stderr']}",
        }

    head_check = _run_git(["rev-parse", "--verify", f"{head_ref}^{{tree}}"])
    if head_check["returncode"] != 0:
        return {
            "ok": False,
            "error": "invalid_head_ref",
            "detail": f"Could not resolve head_ref={head_ref!r}: {head_check['stderr']}",
        }

    resolved_base = base_check["stdout"].strip()
    resolved_head = head_check["stdout"].strip()

    # --- 2) Unified diff (text) ---------------------------------------------
    # --no-color keeps the string machine-readable (no ANSI escape codes).
    # Binary files: git inserts a "Binary files ... differ" line instead of
    # a hunk; we leave that in the unified_diff and mark the file in summary.
    diff_result = _run_git(
        ["diff", "--no-color", "--no-ext-diff", resolved_base, resolved_head]
    )
    if diff_result["returncode"] not in (0, 1):
        # git diff uses 0 = identical, 1 = differences found, >1 = hard error.
        # WHY accept both 0 and 1: differences are the happy path for this tool.
        return {
            "ok": False,
            "error": "git_diff_failed",
            "detail": diff_result["stderr"] or diff_result["stdout"],
        }

    unified_diff = diff_result["stdout"]

    # --- 3) Structured per-file summary -------------------------------------
    # --numstat prints: <added>\t<removed>\t<path>
    # For binary files, added/removed are "-" instead of integers.
    numstat_result = _run_git(
        ["diff", "--numstat", "--no-ext-diff", resolved_base, resolved_head]
    )
    if numstat_result["returncode"] not in (0, 1):
        return {
            "ok": False,
            "error": "git_numstat_failed",
            "detail": numstat_result["stderr"] or numstat_result["stdout"],
        }

    files: list[dict[str, Any]] = []
    total_added = 0
    total_removed = 0

    for line in numstat_result["stdout"].splitlines():
        if not line.strip():
            continue
        # Split into at most 3 parts so paths with tabs (rare) still work.
        parts = line.split("\t", 2)
        if len(parts) != 3:
            # Skip malformed lines rather than crashing the whole tool.
            continue

        added_raw, removed_raw, path = parts
        is_binary = added_raw == "-" and removed_raw == "-"

        if is_binary:
            files.append(
                {
                    "path": path,
                    "lines_added": None,
                    "lines_removed": None,
                    "is_binary": True,
                }
            )
        else:
            added = int(added_raw)
            removed = int(removed_raw)
            total_added += added
            total_removed += removed
            files.append(
                {
                    "path": path,
                    "lines_added": added,
                    "lines_removed": removed,
                    "is_binary": False,
                }
            )

    return {
        "ok": True,
        "base_ref": base_ref,
        "head_ref": head_ref,
        "resolved_base": resolved_base,
        "resolved_head": resolved_head,
        # Empty string is intentional when refs are identical — not an error.
        "unified_diff": unified_diff,
        "files": files,
        "totals": {
            "files_changed": len(files),
            "lines_added": total_added,
            "lines_removed": total_removed,
        },
        "has_changes": len(files) > 0,
    }


def _run_git(args: list[str]) -> dict[str, Any]:
    """Run a git subcommand and capture stdout/stderr as text.

    WHY subprocess (not GitPython / dulwich):
      Phase 0 goal is clarity. Shelling out to `git` matches what you already
      know from the terminal, and keeps the dependency list to just `mcp`.

    WHY capture_output + text=True:
      We want strings we can put straight into the MCP response, not bytes.
    """
    try:
        completed = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            # Don't let a hung git hold the MCP session forever.
            timeout=30,
        )
        return {
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }
    except FileNotFoundError:
        # git binary missing from PATH — common on fresh machines.
        return {
            "returncode": 127,
            "stdout": "",
            "stderr": "git executable not found on PATH",
        }
    except subprocess.TimeoutExpired:
        return {
            "returncode": 124,
            "stdout": "",
            "stderr": f"git {' '.join(args)} timed out after 30s",
        }
