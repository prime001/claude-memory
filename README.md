# claude-memory

A lightweight machine state scanner that generates compact context files for AI coding assistants like Claude Code.

**Problem:** Every new conversation with an AI assistant starts cold. It doesn't know what projects you're running, what's in cron, what Docker containers are up, or where your GAMEPLANs live.

**Solution:** `claude-memory` scans your machine and generates a single `machine-state.md` file that gives the AI full context in seconds — not minutes of back-and-forth questions.

## What it scans

- **Project directories** — detects language, frameworks, config files
- **GAMEPLANs** — reads the first 15 lines of each project's GAMEPLAN.md
- **Git status** — last commit message and how recent
- **Cron jobs** — maps scheduled tasks to their projects
- **Docker containers** — what's running and on which ports

## Quick Start

```bash
# Clone
git clone https://github.com/prime001/claude-memory.git
cd claude-memory

# Install
pip install -r requirements.txt

# Run the setup wizard — it finds your projects automatically
python setup.py

# That's it. machine-state.md is ready.
```

The setup wizard:
1. Scans common directories (`/opt`, `/home`, `/var/www`, `~/projects`, etc.)
2. Shows you what it found and lets you pick which to track
3. Lets you add custom directories
4. Generates `config.yaml` and runs the first scan

To re-run setup later: `python setup.py --reset`

## Configuration

Edit `config.yaml` to point at your directories:

```yaml
scan:
  - name: "My Projects"
    path: /home/user/projects
    depth: 1
    exclude:
      - node_modules
      - .git

  - name: "Web Sites"
    path: /var/www
    depth: 1
```

## Using with Claude Code

### Option 1: Auto-load via CLAUDE.md

Add to your project's `CLAUDE.md`:

```markdown
Before starting work, read /path/to/claude-memory/machine-state.md for machine context.
```

### Option 2: Run on conversation start

```bash
# Refresh state and start Claude Code
python /path/to/claude-memory/scanner.py && claude
```

### Option 3: Cron refresh

```bash
# Refresh every hour
0 * * * * cd /path/to/claude-memory && python scanner.py
```

## Output Formats

```bash
# Markdown (default — optimized for LLM context windows)
python scanner.py

# JSON (for programmatic use)
python scanner.py --json

# Custom output path
python scanner.py --output ~/my-state.md
```

## How it works

1. Walks each configured directory (1 level deep by default)
2. Detects project type by checking for `package.json`, `requirements.txt`, `go.mod`, `Dockerfile`, etc.
3. Reads the first 15 lines of `GAMEPLAN.md` if present
4. Checks git for last commit info
5. Parses `crontab -l` and maps jobs to projects
6. Lists running Docker containers
7. Outputs a compact Markdown file designed to fit in ~2-3K tokens

## Why Markdown?

- Claude Code can read it directly with the `Read` tool
- Collapsible `<details>` blocks keep GAMEPLAN summaries out of the way until needed
- Tables are scannable — the AI can quickly find what it needs
- No database overhead, no dependencies beyond PyYAML

## License

MIT
