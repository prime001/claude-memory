#!/usr/bin/env python3
"""
claude-memory interactive setup wizard.

Scans common directories on the machine, shows the user what it found,
lets them pick which folders to track, and generates a config.yaml.

Usage:
    python configure.py          # Interactive setup
    python configure.py --reset  # Re-run setup from scratch
"""

import os
import sys
import subprocess
from pathlib import Path

# Where we live
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.yaml")


# ── Colors ──────────────────────────────────────────────────────────────────

GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


def color(text, code):
    """Wrap text in ANSI color if stdout is a terminal."""
    if sys.stdout.isatty():
        return f"{code}{text}{RESET}"
    return text


# ── Discovery ──────────────────────────────────────────────────────────────

# Common places people keep projects
COMMON_SCAN_PATHS = [
    "/opt",
    "/home",
    "/var/www",
    "/srv",
    os.path.expanduser("~"),
    os.path.expanduser("~/projects"),
    os.path.expanduser("~/code"),
    os.path.expanduser("~/dev"),
    os.path.expanduser("~/repos"),
    os.path.expanduser("~/src"),
    os.path.expanduser("~/work"),
    os.path.expanduser("~/workspace"),
]

# Directories that are never projects
ALWAYS_SKIP = {
    "__pycache__", "node_modules", ".git", "venv", ".venv",
    "env", ".env", "dist", "build", ".cache", ".npm", ".cargo",
    "snap", "lost+found", ".local", ".config", ".cache",
}


def is_project_dir(path):
    """Check if a directory looks like a project (has code/config files)."""
    p = Path(path)
    project_markers = [
        "GAMEPLAN.md", "README.md", "readme.md",
        "package.json", "requirements.txt", "pyproject.toml",
        "go.mod", "Cargo.toml", "Makefile", "Dockerfile",
        "docker-compose.yml", "docker-compose.yaml",
        ".git", "setup.py", "setup.cfg", "manage.py",
        "index.html", "main.py", "app.py", "server.py",
    ]
    for marker in project_markers:
        try:
            if (p / marker).exists():
                return True
        except PermissionError:
            continue
    return False


def discover_directories():
    """Find directories on the machine that contain projects."""
    found = {}  # path -> {project_count, sample_projects}

    seen = set()
    for scan_path in COMMON_SCAN_PATHS:
        real = os.path.realpath(scan_path)
        if real in seen:
            continue
        seen.add(real)

        if not os.path.isdir(scan_path):
            continue

        # Check for projects 1 level deep
        try:
            subdirs = sorted(os.listdir(scan_path))
        except PermissionError:
            continue

        projects = []
        for name in subdirs:
            full = os.path.join(scan_path, name)
            if not os.path.isdir(full):
                continue
            if name.startswith(".") or name in ALWAYS_SKIP:
                continue
            if is_project_dir(full):
                projects.append(name)

        if projects:
            found[scan_path] = {
                "count": len(projects),
                "samples": projects[:8],
                "total_dirs": len([
                    d for d in subdirs
                    if os.path.isdir(os.path.join(scan_path, d))
                    and not d.startswith(".")
                    and d not in ALWAYS_SKIP
                ]),
            }

    return found


def prompt_yn(question, default=True):
    """Ask a yes/no question. Returns bool."""
    suffix = "[Y/n]" if default else "[y/N]"
    while True:
        answer = input(f"  {question} {suffix} ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  Please enter y or n.")


def prompt_path(question):
    """Ask for a directory path with tab completion hint."""
    while True:
        path = input(f"  {question}: ").strip()
        if not path:
            return None
        path = os.path.expanduser(path)
        if os.path.isdir(path):
            return path
        print(f"  {color('Not found:', YELLOW)} {path}")
        print(f"  Enter a valid directory path or press Enter to skip.")


def prompt_name(question, default=""):
    """Ask for a display name."""
    answer = input(f"  {question} [{default}]: ").strip()
    return answer or default


def prompt_excludes(scan_path, total_dirs):
    """Ask if there are directories to exclude from scanning."""
    if not prompt_yn("Exclude any subdirectories from scanning?", default=False):
        return []

    print(f"  Enter directory names to exclude (comma-separated):")
    raw = input(f"  > ").strip()
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


# ── Config generation ──────────────────────────────────────────────────────

def generate_config(scans, output_path):
    """Generate config.yaml content."""
    lines = [
        "# claude-memory scanner configuration",
        "# Generated by setup wizard. Edit anytime.",
        "",
        f"output: {output_path}",
        "",
        "# Directories to scan for projects",
        "scan:",
    ]

    for scan in scans:
        lines.append(f'  - name: "{scan["name"]}"')
        lines.append(f'    path: {scan["path"]}')
        if scan.get("exclude"):
            lines.append("    exclude:")
            for ex in scan["exclude"]:
                lines.append(f"      - {ex}")
        lines.append("")

    lines.append("# GAMEPLAN summary: max lines to include per project")
    lines.append("gameplan_max_lines: 15")
    lines.append("")

    return "\n".join(lines)


# ── Claude Code integration helpers ────────────────────────────────────────

def _setup_mcp_server(output_path):
    """Guide the user through MCP server setup."""
    print()
    print(color("  Installing MCP dependency...", BOLD))

    # Check if mcp is already installed
    result = subprocess.run(
        [sys.executable, "-c", "import mcp; print(mcp.__version__)"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        # Try pip install
        print("  Running: pip install mcp[cli]")
        pip_result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "mcp[cli]"],
            capture_output=True, text=True,
        )
        if pip_result.returncode != 0:
            print(color("  pip install failed. You may need to install manually:", YELLOW))
            print(f"    pip install mcp[cli]")
            print()
            print("  Then add this to your Claude Code MCP config:")
            _print_mcp_config()
            return
        print(color("  mcp[cli] installed.", GREEN))
    else:
        print(f"  mcp already installed (v{result.stdout.strip()})")

    # Try to auto-configure Claude Code
    settings_path = os.path.expanduser("~/.claude/settings.json")
    print()

    if os.path.isfile(settings_path):
        try:
            import json as _json
            with open(settings_path) as f:
                settings = _json.load(f)
            if not isinstance(settings, dict):
                print(color(f"  Warning: {settings_path} is not a JSON object, starting fresh.", YELLOW))
                settings = {}
        except (ValueError, OSError) as e:
            print(color(f"  Warning: Could not parse {settings_path}: {e}", YELLOW))
            settings = {}
    else:
        settings = {}

    if prompt_yn("Auto-add MCP server to Claude Code settings?"):
        if "mcpServers" not in settings:
            settings["mcpServers"] = {}

        settings["mcpServers"]["memory"] = {
            "command": sys.executable,
            "args": [os.path.join(SCRIPT_DIR, "mcp_server.py")],
        }

        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        import json as _json
        with open(settings_path, "w") as f:
            _json.dump(settings, f, indent=2)
            f.write("\n")

        print(color(f"  Added 'memory' MCP server to {settings_path}", GREEN))
        print()
        print(color("  Setup complete!", GREEN))
        print(f"  Restart Claude Code and ask: {color('\"what\\'s on this machine?\"', CYAN)}")
        print()
    else:
        print()
        print("  Add this to your Claude Code MCP config manually:")
        _print_mcp_config()


def _print_mcp_config():
    """Print the MCP config snippet for manual setup."""
    server_path = os.path.join(SCRIPT_DIR, "mcp_server.py")
    print()
    print(f"  {color('~/.claude/settings.json', CYAN)}:")
    print(f'  {{')
    print(f'    "mcpServers": {{')
    print(f'      "memory": {{')
    print(f'        "command": "python3",')
    print(f'        "args": ["{server_path}"]')
    print(f'      }}')
    print(f'    }}')
    print(f'  }}')
    print()


def _setup_claude_md(output_path):
    """Guide the user through CLAUDE.md setup."""
    print()

    # Find or create CLAUDE.md
    candidates = [
        os.path.expanduser("~/CLAUDE.md"),
        os.path.expanduser("~/.claude/CLAUDE.md"),
        "/CLAUDE.md",
    ]

    # Check if any exist
    existing = None
    for c in candidates:
        if os.path.isfile(c):
            existing = c
            break

    if existing:
        target = existing
        print(f"  Found existing: {color(target, CYAN)}")
    else:
        target = candidates[0]
        print(f"  Will create: {color(target, CYAN)}")

    snippet = (
        f"\n## Machine Context\n"
        f"At the start of a conversation, read `{output_path}` "
        f"for full machine context (projects, cron, Docker, GAMEPLANs).\n"
    )

    if prompt_yn(f"Add machine-state reference to {target}?"):
        # Check if already there
        if existing:
            with open(existing) as f:
                content = f.read()
            if "machine-state" in content:
                print(color("  Already referenced in CLAUDE.md, skipping.", YELLOW))
                print()
                print(color("  Setup complete!", GREEN))
                return

        with open(target, "a") as f:
            f.write(snippet)

        print(color(f"  Added to {target}", GREEN))
    else:
        print()
        print("  Add this to any CLAUDE.md manually:")
        print(f"  {color(snippet.strip(), DIM)}")

    print()
    print(color("  Setup complete!", GREEN))
    print(f"  Claude will read {color(output_path, CYAN)} for context.")
    print(f"  Rescan anytime: python3 scanner.py")
    print()


# ── Main setup flow ───────────────────────────────────────────────────────

def run_setup():
    print()
    print(color("=" * 60, CYAN))
    print(color("  claude-memory setup", BOLD))
    print(color("  Machine state scanner for AI coding assistants", DIM))
    print(color("=" * 60, CYAN))
    print()

    # Check for existing config
    if os.path.exists(CONFIG_PATH):
        if "--reset" not in sys.argv:
            print(f"  Config already exists at {color(CONFIG_PATH, CYAN)}")
            if not prompt_yn("Overwrite and re-run setup?", default=False):
                print("  Setup cancelled. Run with --reset to force.")
                return
        print()

    # Step 1: Discover directories
    print(color("Step 1: Scanning your machine for project directories...", BOLD))
    print()

    discovered = discover_directories()

    if not discovered:
        print("  No project directories found automatically.")
    else:
        print(f"  Found {color(str(len(discovered)), GREEN)} directories with projects:\n")
        for path, info in discovered.items():
            samples = ", ".join(info["samples"][:5])
            extra = f" +{info['count'] - 5} more" if info["count"] > 5 else ""
            print(f"  {color(path, CYAN)} — {info['count']} projects")
            print(f"    {color(samples + extra, DIM)}")
            print()

    # Step 2: Let user pick which to scan
    print(color("Step 2: Choose which directories to scan", BOLD))
    print()

    scans = []

    for path, info in discovered.items():
        samples = ", ".join(info["samples"][:4])
        extra = f" +{info['count'] - 4} more" if info["count"] > 4 else ""

        if prompt_yn(f"Scan {color(path, CYAN)}? ({info['count']} projects: {samples}{extra})"):
            # Ask for a display name
            default_name = os.path.basename(path).title() or path
            # Make sensible defaults
            if path == "/opt":
                default_name = "Programs (/opt)"
            elif path == "/var/www":
                default_name = "Websites (/var/www)"
            elif path == os.path.expanduser("~"):
                default_name = "Home Directory"
            elif "mcp" in path.lower():
                default_name = "MCP Servers"

            name = prompt_name("Display name for this section", default_name)

            # Ask about excludes
            excludes = prompt_excludes(path, info["total_dirs"])

            scans.append({
                "name": name,
                "path": path,
                "exclude": excludes,
            })
            print()

    # Step 3: Add custom directories
    print(color("Step 3: Add any additional directories", BOLD))
    print()

    while True:
        if not prompt_yn("Add another directory to scan?", default=False):
            break

        path = prompt_path("Directory path (e.g. /home/user/projects)")
        if not path:
            continue

        # Quick scan to show what's in it
        try:
            subdirs = [
                d for d in sorted(os.listdir(path))
                if os.path.isdir(os.path.join(path, d))
                and not d.startswith(".")
                and d not in ALWAYS_SKIP
            ]
        except PermissionError:
            print(f"  {color('Permission denied', YELLOW)}")
            continue

        if subdirs:
            print(f"  Found {len(subdirs)} subdirectories: {', '.join(subdirs[:6])}")
        else:
            print(f"  {color('No subdirectories found', YELLOW)}")

        name = prompt_name("Display name", os.path.basename(path).title())
        excludes = prompt_excludes(path, len(subdirs))

        scans.append({
            "name": name,
            "path": path,
            "exclude": excludes,
        })
        print()

    if not scans:
        print(color("  No directories selected. Nothing to do.", YELLOW))
        return

    # Step 4: Output location
    print(color("Step 4: Output settings", BOLD))
    print()

    default_output = os.path.join(SCRIPT_DIR, "machine-state.md")
    print(f"  Default output: {color(default_output, CYAN)}")
    custom = input(f"  Custom path (Enter to keep default): ").strip()
    output_path = os.path.expanduser(custom) if custom else default_output
    print()

    # Step 5: Generate config
    print(color("Step 5: Generating config...", BOLD))
    print()

    config_content = generate_config(scans, output_path)

    # Show preview
    print(color("  Config preview:", DIM))
    print(color("  " + "-" * 50, DIM))
    for line in config_content.split("\n"):
        print(f"  {color(line, DIM)}")
    print(color("  " + "-" * 50, DIM))
    print()

    if not prompt_yn("Save this config?"):
        print("  Setup cancelled.")
        return

    with open(CONFIG_PATH, "w") as f:
        f.write(config_content)

    print(f"\n  {color('Config saved to:', GREEN)} {CONFIG_PATH}")

    # Step 6: Run first scan
    print()
    if prompt_yn("Run the scanner now to generate your first machine-state.md?"):
        print()
        print(color("  Running scanner...", BOLD))
        result = subprocess.run(
            [sys.executable, os.path.join(SCRIPT_DIR, "scanner.py")],
            cwd=SCRIPT_DIR,
        )
        if result.returncode != 0:
            print(color("  Scanner failed. Check config.yaml and try again.", YELLOW))
            return
    else:
        print()
        print(color("  Config saved. Run python3 scanner.py when ready.", GREEN))
        return

    # Step 7: Claude Code integration
    print()
    print(color("Step 7: Connect to Claude Code", BOLD))
    print()
    print("  How do you want Claude to load your machine context?")
    print()
    print(f"    {color('1', CYAN)} — MCP Server (recommended)")
    print(f"        Claude auto-loads context when you ask about your machine.")
    print(f"        Requires: pip install mcp[cli]")
    print()
    print(f"    {color('2', CYAN)} — CLAUDE.md (zero dependencies)")
    print(f"        Adds a line to your project config so Claude reads the file.")
    print()
    print(f"    {color('3', CYAN)} — Skip (I'll set it up myself)")
    print()

    while True:
        choice = input("  Choose [1/2/3]: ").strip()
        if choice in ("1", "2", "3"):
            break
        print("  Enter 1, 2, or 3.")

    if choice == "1":
        _setup_mcp_server(output_path)
    elif choice == "2":
        _setup_claude_md(output_path)
    else:
        print()
        print(color("  Setup complete!", GREEN))
        print(f"  Machine state: {color(output_path, CYAN)}")
        print(f"  Rescan anytime: python3 scanner.py")
        print()


if __name__ == "__main__":
    run_setup()
