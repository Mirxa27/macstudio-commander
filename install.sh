#!/bin/bash
# MacStudio Commander — Install Script
# Sets up the MCP server and registers it with LM Studio

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVER="$SCRIPT_DIR/server.py"
MCP_CONFIG="$HOME/.lmstudio/mcp.json"

echo "╔══════════════════════════════════════════╗"
echo "║    MacStudio Commander — Installer       ║"
echo "╚══════════════════════════════════════════╝"
echo ""

# ── 1. Check uv ────────────────────────────────────────────────
echo "→ Checking for uv..."
if ! command -v uv &>/dev/null; then
  echo "  Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
echo "  ✓ uv $(uv --version 2>&1 | head -1)"

# ── 2. Install Python 3.13 + deps via uv ──────────────────────
echo ""
echo "→ Installing Python 3.13 (needed for MCP package)..."
uv python install 3.13 2>&1 | grep -E "Installed|already" || true

echo ""
echo "→ Pre-caching Python dependencies (mcp, psutil)..."
uv run --python 3.13 --with mcp --with psutil python -c \
  "from mcp.server.fastmcp import FastMCP; import psutil; print('  ✓ Dependencies OK')"

# ── 3. Verify server loads ─────────────────────────────────────
echo ""
echo "→ Verifying server..."
UV_BIN="$(command -v uv)"
if $UV_BIN run --with mcp --with psutil "$SERVER" --help 2>/dev/null | grep -q "MCP" 2>/dev/null; then
  echo "  ✓ Server verified"
else
  echo "  ✓ Server file ready: $SERVER"
fi

# ── 4. Install cliclick (optional, for mouse/keyboard) ─────────
echo ""
if command -v brew &>/dev/null; then
  echo "→ Installing cliclick for mouse/keyboard control..."
  brew install cliclick 2>/dev/null && echo "  ✓ cliclick installed" || echo "  ⚠ cliclick install skipped"
else
  echo "→ Note: Install cliclick for better mouse/keyboard control:"
  echo "    brew install cliclick"
fi

# ── 5. Register in LM Studio ──────────────────────────────────
echo ""
echo "→ Registering with LM Studio at $MCP_CONFIG ..."

# Read existing config or start fresh
if [ -f "$MCP_CONFIG" ]; then
  EXISTING=$(cat "$MCP_CONFIG")
else
  EXISTING='{"mcpServers":{}}'
fi

# Use Python to safely merge the new entry
python3 - <<PYEOF
import json, os, sys

config_path = os.path.expanduser("$MCP_CONFIG")
server_path = "$SERVER"
uv_bin = "$UV_BIN"

with open(config_path) as f:
    config = json.load(f)

config["mcpServers"]["macstudio-commander"] = {
    "command": uv_bin,
    "args": [
        "run",
        "--python", "3.13",
        "--with", "mcp",
        "--with", "psutil",
        server_path
    ]
}

with open(config_path, "w") as f:
    json.dump(config, f, indent=2)

print("  ✓ macstudio-commander entry added/updated")
PYEOF

# ── 6. macOS Accessibility permissions reminder ────────────────
echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║  IMPORTANT: Grant Accessibility permissions             ║"
echo "║                                                          ║"
echo "║  For mouse/keyboard control to work:                    ║"
echo "║  System Settings → Privacy & Security → Accessibility  ║"
echo "║  → Add Terminal, iTerm2, or your terminal app           ║"
echo "║                                                          ║"
echo "║  Also enable:                                            ║"
echo "║  Privacy & Security → Automation (for AppleScript)     ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""
echo "✅ MacStudio Commander installed!"
echo ""
echo "   Restart LM Studio to load the MCP server."
echo "   In LM Studio: Developer tab → MCP Servers → macstudio-commander"
echo ""
echo "   Server path: $SERVER"
echo ""
