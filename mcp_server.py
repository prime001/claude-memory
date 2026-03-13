#!/usr/bin/env python3
"""
claude-memory MCP server — Gives AI assistants instant machine context.

Exposes machine state (projects, cron, Docker, GAMEPLANs) as MCP tools
so Claude Code can automatically load context when you ask about your machine.

Usage:
    # Run directly (for testing)
    python mcp_server.py

    # Add to Claude Code's MCP config (~/.claude/settings.json):
    {
      "mcpServers": {
        "memory": {
          "command": "python3",
          "args": ["/path/to/claude-memory/mcp_server.py"]
        }
      }
    }
"""

import json
import logging
import os
import subprocess
import sys
import time

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("claude-memory")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MACHINE_STATE = os.path.join(SCRIPT_DIR, "machine-state.md")
SCANNER_SCRIPT = os.path.join(SCRIPT_DIR, "scanner.py")
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
MAX_AGE_SECONDS = 3600  # Auto-refresh if older than 1 hour


def _ensure_fresh_state():
    """Re-run the scanner if machine-state.md is stale or missing."""
    needs_refresh = True

    if os.path.isfile(MACHINE_STATE):
        age = time.time() - os.path.getmtime(MACHINE_STATE)
        needs_refresh = age > MAX_AGE_SECONDS

    if needs_refresh and os.path.isfile(SCANNER_SCRIPT) and os.path.isfile(CONFIG_FILE):
        logger.info("Machine state is stale, refreshing...")
        try:
            result = subprocess.run(
                [sys.executable, SCANNER_SCRIPT],
                capture_output=True, text=True, timeout=60,
                cwd=SCRIPT_DIR,
            )
            if result.returncode != 0:
                logger.warning("Scanner failed: %s", result.stderr.strip()[:200])
        except subprocess.TimeoutExpired:
            logger.warning("Scanner timed out after 60s")
        except OSError as e:
            logger.warning("Failed to run scanner: %s", e)


def _read_state():
    """Read machine-state.md, refreshing first if needed."""
    _ensure_fresh_state()

    if os.path.isfile(MACHINE_STATE):
        with open(MACHINE_STATE) as f:
            return f.read()

    return (
        "machine-state.md not found. Run setup first:\n"
        f"  cd {SCRIPT_DIR} && python3 configure.py"
    )


def _read_compact():
    """Run scanner in compact mode and return table-only output."""
    if not os.path.isfile(SCANNER_SCRIPT):
        return _read_state()

    try:
        result = subprocess.run(
            [sys.executable, SCANNER_SCRIPT, "--compact", "--output", "/dev/stdout"],
            capture_output=True, text=True, timeout=60,
            cwd=SCRIPT_DIR,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
    except (subprocess.TimeoutExpired, OSError):
        pass

    return _read_state()


# ── MCP Server ─────────────────────────────────────────────────────────────

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    if __name__ == "__main__":
        print("Error: 'mcp' package not installed.", file=sys.stderr)
        print("Install it with: pip install mcp[cli]", file=sys.stderr)
        print("Or use the CLAUDE.md approach instead (no MCP needed).", file=sys.stderr)
        sys.exit(1)
    raise

mcp = FastMCP(
    "claude-memory",
    instructions=(
        "claude-memory provides machine context -- what projects exist, "
        "what's in cron, what Docker containers are running, and GAMEPLAN summaries. "
        "Use get_machine_state when the user asks 'what do we have going on', "
        "'what's on this machine', 'what's running', 'show me my projects', "
        "'give me context', or at the start of a conversation when you need "
        "to understand what's on this machine. "
        "Use get_machine_state_compact for a shorter summary (table only, no GAMEPLAN details). "
        "Use refresh_machine_state to force a fresh scan."
    ),
)


@mcp.tool()
async def get_machine_state() -> str:
    """Get full machine context: all projects, cron jobs, Docker containers, GAMEPLANs.

    Returns a compact Markdown summary of everything on this machine.
    Auto-refreshes if the state is older than 1 hour.

    Use this when the user asks about their projects, what's running,
    what needs attention, or when you need context about the machine.
    """
    return _read_state()


@mcp.tool()
async def get_machine_state_compact() -> str:
    """Get a shorter machine summary: project table only, no GAMEPLAN details.

    Use this for quick lookups or when context window budget is tight.
    Returns just the project tables and counts (cron/Docker).
    """
    return _read_compact()


@mcp.tool()
async def refresh_machine_state() -> str:
    """Force a fresh scan of the machine and return updated state.

    Use this when the user says 'refresh', 'rescan', or when you suspect
    the state might be outdated (e.g. after they made changes).
    """
    if not os.path.isfile(SCANNER_SCRIPT):
        return json.dumps({"error": "scanner.py not found"})

    try:
        result = subprocess.run(
            [sys.executable, SCANNER_SCRIPT],
            capture_output=True, text=True, timeout=60,
            cwd=SCRIPT_DIR,
        )
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip()[:500]})
    except subprocess.TimeoutExpired:
        return json.dumps({"error": "Scanner timed out after 60s"})
    except OSError as e:
        return json.dumps({"error": str(e)})

    return _read_state()


if __name__ == "__main__":
    mcp.run(transport="stdio")
