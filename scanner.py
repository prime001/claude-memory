#!/usr/bin/env python3
"""
claude-memory scanner — Builds a compact machine state index for AI assistants.

Scans configured directories, detects project types, reads GAMEPLANs,
and generates a compact summary file that fits in an LLM context window.

Usage:
    python scanner.py                    # Scan and generate state file
    python scanner.py --output custom.md # Custom output path
    python scanner.py --config config.yaml  # Custom config
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml


DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")
DEFAULT_OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "machine-state.md")


def load_config(config_path):
    """Load scanner configuration from YAML."""
    with open(config_path) as f:
        return yaml.safe_load(f)


def detect_project_type(project_path):
    """Detect the primary language/framework of a project."""
    p = Path(project_path)
    indicators = {
        "go": ["go.mod", "go.work", "go.sum"],
        "python": ["requirements.txt", "pyproject.toml", "setup.py", "Pipfile"],
        "node": ["package.json"],
        "rust": ["Cargo.toml"],
        "docker": ["Dockerfile", "docker-compose.yml", "docker-compose.yaml"],
        "static-site": ["index.html"],
    }

    detected = []
    for lang, files in indicators.items():
        for f in files:
            if (p / f).exists():
                detected.append(lang)
                break

    return detected or ["unknown"]


def get_git_info(project_path):
    """Get basic git info if available."""
    git_dir = Path(project_path) / ".git"
    if not git_dir.exists():
        return None

    info = {}
    try:
        result = subprocess.run(
            ["git", "-C", project_path, "log", "-1", "--format=%H|%s|%ar"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            parts = result.stdout.strip().split("|", 2)
            if len(parts) == 3:
                info["last_commit"] = parts[1]
                info["last_commit_ago"] = parts[2]
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    try:
        result = subprocess.run(
            ["git", "-C", project_path, "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info["remote"] = result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    return info if info else None


def read_gameplan_summary(project_path, max_lines=15):
    """Read the first N meaningful lines of a GAMEPLAN.md for a compact summary."""
    gp = Path(project_path) / "GAMEPLAN.md"
    if not gp.exists():
        return None

    lines = []
    try:
        with open(gp) as f:
            for line in f:
                line = line.rstrip()
                # Skip empty lines at the start
                if not lines and not line:
                    continue
                lines.append(line)
                if len(lines) >= max_lines:
                    break
    except (OSError, UnicodeDecodeError):
        return None

    return "\n".join(lines) if lines else None


def scan_directory(scan_path, scan_config):
    """Scan a directory and return project summaries."""
    p = Path(scan_path)
    if not p.is_dir():
        return []

    projects = []
    exclude = set(scan_config.get("exclude", []))
    max_depth = scan_config.get("depth", 1)

    for entry in sorted(p.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith("."):
            continue
        if entry.name in exclude:
            continue

        project = {
            "name": entry.name,
            "path": str(entry),
            "type": detect_project_type(str(entry)),
        }

        # Check key files
        project["has_gameplan"] = (entry / "GAMEPLAN.md").exists()
        project["has_env"] = (entry / ".env").exists()
        project["has_docker"] = (
            (entry / "Dockerfile").exists()
            or (entry / "docker-compose.yml").exists()
            or (entry / "docker-compose.yaml").exists()
        )
        project["has_venv"] = (
            (entry / "venv").exists()
            or (entry / "node_modules").exists()
            or (entry / ".venv").exists()
        )

        # Git info
        project["git"] = get_git_info(str(entry))

        # GAMEPLAN summary
        if project["has_gameplan"]:
            project["gameplan_summary"] = read_gameplan_summary(str(entry))

        # Count files (shallow)
        try:
            file_count = sum(1 for _ in entry.iterdir() if _.is_file())
            project["file_count"] = file_count
        except PermissionError:
            project["file_count"] = 0

        projects.append(project)

    return projects


def get_cron_jobs():
    """Parse current user's crontab into a structured list."""
    try:
        result = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return []
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []

    jobs = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # Parse cron line: 5 time fields + command
        parts = line.split(None, 5)
        if len(parts) >= 6:
            jobs.append({
                "schedule": " ".join(parts[:5]),
                "command": parts[5],
            })
    return jobs


def get_docker_containers():
    """Get running Docker containers."""
    try:
        result = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}\t{{.Status}}\t{{.Ports}}"],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            return []
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []

    containers = []
    for line in result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split("\t")
        containers.append({
            "name": parts[0] if len(parts) > 0 else "",
            "status": parts[1] if len(parts) > 1 else "",
            "ports": parts[2] if len(parts) > 2 else "",
        })
    return containers


def get_listening_ports():
    """Get listening TCP ports."""
    try:
        result = subprocess.run(
            ["ss", "-tlnp"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return []
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []

    ports = []
    for line in result.stdout.strip().split("\n")[1:]:  # Skip header
        parts = line.split()
        if len(parts) >= 4:
            local = parts[3]
            process = parts[-1] if "users:" in parts[-1] else ""
            ports.append({"listen": local, "process": process})
    return ports


def match_crons_to_project(cron_jobs, project_path):
    """Find cron jobs that reference a project path."""
    matches = []
    name = os.path.basename(project_path)
    for job in cron_jobs:
        cmd = job["command"]
        if project_path in cmd or f"/{name}/" in cmd or f"/{name} " in cmd:
            matches.append(f"{job['schedule']} — {cmd[:80]}")
    return matches


def generate_markdown(config, scan_results, cron_jobs, containers):
    """Generate the compact machine-state.md file."""
    hostname = os.uname().nodename
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"# Machine State: {hostname}",
        f"_Auto-generated by claude-memory scanner — {now}_",
        "",
        "Use this file to quickly understand what's running on this machine.",
        "For deeper context on any project, read its `GAMEPLAN.md`.",
        "",
    ]

    # Scan results per directory
    for scan_name, projects in scan_results.items():
        lines.append(f"## {scan_name}")
        lines.append("")

        if not projects:
            lines.append("_No projects found._")
            lines.append("")
            continue

        # Table header
        lines.append("| Project | Type | GAMEPLAN | Docker | Cron | Git Activity |")
        lines.append("|---------|------|---------|--------|------|-------------|")

        for proj in projects:
            types = ", ".join(proj["type"])
            gp = "Y" if proj["has_gameplan"] else "-"
            docker = "Y" if proj["has_docker"] else "-"

            # Match cron jobs
            cron_matches = match_crons_to_project(cron_jobs, proj["path"])
            cron_col = f"{len(cron_matches)} jobs" if cron_matches else "-"

            # Git activity
            git_col = "-"
            if proj.get("git"):
                git_col = proj["git"].get("last_commit_ago", "-")

            lines.append(f"| **{proj['name']}** | {types} | {gp} | {docker} | {cron_col} | {git_col} |")

        lines.append("")

        # GAMEPLAN summaries (compact)
        has_summaries = [p for p in projects if p.get("gameplan_summary")]
        if has_summaries:
            lines.append("<details>")
            lines.append(f"<summary>GAMEPLAN summaries ({len(has_summaries)} projects)</summary>")
            lines.append("")
            for proj in has_summaries:
                lines.append(f"### {proj['name']}")
                lines.append(f"📂 `{proj['path']}`")
                lines.append("```")
                lines.append(proj["gameplan_summary"])
                lines.append("```")
                lines.append("")
            lines.append("</details>")
            lines.append("")

    # Docker containers
    if containers:
        lines.append("## Docker Containers")
        lines.append("")
        lines.append("| Container | Status |")
        lines.append("|-----------|--------|")
        for c in containers:
            lines.append(f"| {c['name']} | {c['status'][:30]} |")
        lines.append("")

    # Cron summary
    if cron_jobs:
        lines.append("## Cron Jobs")
        lines.append("")
        lines.append(f"_{len(cron_jobs)} scheduled jobs total._")
        lines.append("")
        lines.append("```")
        for job in cron_jobs:
            lines.append(f"{job['schedule']}  {job['command'][:100]}")
        lines.append("```")
        lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="claude-memory: Machine state scanner for AI context")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Config file path")
    parser.add_argument("--output", default=None, help="Output file path (overrides config)")
    parser.add_argument("--json", action="store_true", help="Output raw JSON instead of Markdown")
    args = parser.parse_args()

    # Load config
    config = load_config(args.config)

    output_path = args.output or config.get("output", DEFAULT_OUTPUT_PATH)

    # Scan directories
    scan_results = {}
    for scan in config.get("scan", []):
        name = scan.get("name", scan["path"])
        projects = scan_directory(scan["path"], scan)
        scan_results[name] = projects

    # System info
    cron_jobs = get_cron_jobs()
    containers = get_docker_containers()

    if args.json:
        output = json.dumps({
            "hostname": os.uname().nodename,
            "generated_at": datetime.now().isoformat(),
            "scans": {k: v for k, v in scan_results.items()},
            "cron_jobs": cron_jobs,
            "docker_containers": containers,
        }, indent=2, default=str)
    else:
        output = generate_markdown(config, scan_results, cron_jobs, containers)

    # Write output
    with open(output_path, "w") as f:
        f.write(output)

    print(f"Machine state written to {output_path}")
    print(f"  Scanned: {sum(len(v) for v in scan_results.values())} projects")
    print(f"  Cron jobs: {len(cron_jobs)}")
    print(f"  Docker containers: {len(containers)}")


if __name__ == "__main__":
    main()
