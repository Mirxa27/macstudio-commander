#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=1.0.0",
#   "psutil>=5.9.0",
# ]
# ///
"""
MacStudio Commander — Full macOS Control MCP Server
Gives AI agents complete control over the Mac:
  terminal, files, apps, browser, mouse/keyboard, screen, system
Optimized for small models: clear tool names, simple params, rich examples.
"""

import os
import sys
import json
import shutil
import base64
import signal
import tempfile
import textwrap
import subprocess
import traceback
from pathlib import Path
from typing import Optional
from datetime import datetime

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "MacStudio Commander",
    instructions=(
        "Complete macOS control for AI agents. "
        "Covers: terminal commands, file I/O, app launch/quit, "
        "Chrome/Safari browser, mouse clicks, keyboard typing, "
        "screenshots, clipboard, system info, notifications, git, npm. "
        "Start with list_tools() if unsure which tool to use."
    ),
)

# ─────────────────────────────────────────────
# INTERNAL HELPERS (not exposed as MCP tools)
# ─────────────────────────────────────────────

def _sh(cmd: str, cwd: str = None, timeout: int = 60, env: dict = None) -> dict:
    """Run a zsh shell command, return {stdout, stderr, returncode, success}."""
    e = os.environ.copy()
    if env:
        e.update(env)
    try:
        r = subprocess.run(
            cmd, shell=True, capture_output=True, text=True,
            timeout=timeout, cwd=cwd or os.path.expanduser("~"),
            executable="/bin/zsh", env=e,
        )
        return {"stdout": r.stdout, "stderr": r.stderr,
                "returncode": r.returncode, "success": r.returncode == 0}
    except subprocess.TimeoutExpired:
        return {"stdout": "", "stderr": f"Timed out after {timeout}s",
                "returncode": -1, "success": False}
    except Exception as exc:
        return {"stdout": "", "stderr": str(exc), "returncode": -1, "success": False}


def _osa(script: str) -> dict:
    """Run AppleScript via osascript."""
    return _sh(f"osascript -e {json.dumps(script)}", timeout=15)


def _expand(path: str) -> str:
    """Expand ~ and $ENV_VARS then resolve to absolute path."""
    return str(Path(os.path.expandvars(os.path.expanduser(path))).resolve())


def _ok(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


# AppleScript key codes for special keys
_KEY_CODES = {
    "return": 36, "enter": 36, "tab": 48, "escape": 53, "esc": 53,
    "space": 49, "delete": 51, "backspace": 51, "forward_delete": 117,
    "up": 126, "down": 125, "left": 123, "right": 124,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99,  "f4": 118, "f5": 96,
    "f6": 97,  "f7": 98,  "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}

_MOD_MAP = {
    "cmd": "command down", "command": "command down",
    "opt": "option down",  "option": "option down", "alt": "option down",
    "ctrl": "control down", "control": "control down",
    "shift": "shift down",
}

CLICLICK = shutil.which("cliclick")  # optional, brew install cliclick


# ══════════════════════════════════════════════════════════════════
# 1. TERMINAL / SHELL
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def run_command(
    command: str,
    working_dir: str = "~",
    timeout_seconds: int = 60,
) -> str:
    """
    Run ANY shell command on the Mac and get the output back.

    This is the most powerful tool — you can run anything: ls, git, python,
    npm, curl, brew, xcode-select, ffmpeg, etc.

    Args:
        command:         Full shell command string. Supports pipes, &&, variables.
                         Examples:
                           "ls -la ~/Desktop"
                           "cd ~/myapp && npm install"
                           "python3 script.py --flag value"
                           "git log --oneline -10"
                           "curl -s https://api.example.com/data | jq '.'"
        working_dir:     Directory to run in. Default: home (~).
        timeout_seconds: Kill if it runs longer than this. Default: 60.

    Returns:
        JSON with stdout, stderr, returncode (0 = success), success (true/false).
    """
    cwd = _expand(working_dir)
    result = _sh(command, cwd=cwd, timeout=timeout_seconds)
    result["working_dir"] = cwd
    return _ok(result)


@mcp.tool()
def run_python(code: str, timeout_seconds: int = 30) -> str:
    """
    Execute Python code and return its output.

    Args:
        code:            Python source code to run. Use print() for output.
                         Example:
                           import math
                           print(math.sqrt(144))
        timeout_seconds: Kill if it runs longer than this.

    Returns:
        JSON with stdout, stderr, returncode, success.
    """
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write(code)
        tmp = f.name
    try:
        r = _sh(f"{sys.executable} {tmp}", timeout=timeout_seconds)
        return _ok(r)
    finally:
        os.unlink(tmp)


@mcp.tool()
def list_processes(name_filter: str = "") -> str:
    """
    List running processes on the Mac.

    Args:
        name_filter: Optional: only show processes whose name contains this string.
                     Example: "python", "node", "chrome"

    Returns:
        JSON list sorted by CPU usage: [{pid, name, cpu_percent, memory_percent, status}]
    """
    if HAS_PSUTIL:
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent", "status"]):
            try:
                info = p.info
                if name_filter and name_filter.lower() not in (info["name"] or "").lower():
                    continue
                procs.append({
                    "pid": info["pid"],
                    "name": info["name"],
                    "cpu": info["cpu_percent"],
                    "mem": round(info["memory_percent"] or 0, 2),
                    "status": info["status"],
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        procs.sort(key=lambda x: x["cpu"] or 0, reverse=True)
        return _ok({"count": len(procs), "processes": procs[:60]})
    result = _sh(f"ps aux{f' | grep {name_filter}' if name_filter else ''} | head -50")
    return _ok({"output": result["stdout"]})


@mcp.tool()
def kill_process(pid: Optional[int] = None, name: Optional[str] = None, force: bool = False) -> str:
    """
    Stop / kill a running process.

    Provide either pid OR name (not both).

    Args:
        pid:   Process ID number to kill. Example: 1234
        name:  Process name to kill (kills all matches). Example: "node", "python3"
        force: True = immediate kill (SIGKILL). False = graceful quit (SIGTERM).

    Returns:
        Success or error message.
    """
    sig = "KILL" if force else "TERM"
    if pid:
        r = _sh(f"kill -{sig} {pid}")
        msg = f"Sent {sig} to PID {pid}"
    elif name:
        r = _sh(f"pkill -{sig} -f {json.dumps(name)}")
        msg = f"Sent {sig} to processes matching '{name}'"
    else:
        return _ok({"error": "Provide pid or name."})
    return _ok({"success": r["success"], "message": msg, "stderr": r["stderr"]})


@mcp.tool()
def start_background_process(command: str, working_dir: str = "~", log_file: str = "") -> str:
    """
    Start a long-running command in the background (non-blocking).

    Use this for servers, watchers, dev servers, etc.

    Args:
        command:     Command to run. Example: "python3 app.py" or "npm run dev"
        working_dir: Directory to run from. Default: ~
        log_file:    Path to write stdout/stderr. Example: "~/app.log"
                     Leave empty to discard output.

    Returns:
        JSON confirming the background process was started.
    """
    cwd = _expand(working_dir)
    log = _expand(log_file) if log_file else "/dev/null"
    _sh(f"nohup {command} > {log} 2>&1 &", cwd=cwd)
    return _ok({"success": True, "command": command, "working_dir": cwd, "log": log})


# ══════════════════════════════════════════════════════════════════
# 2. FILE SYSTEM
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def read_file(path: str, start_line: int = 1, end_line: int = 0) -> str:
    """
    Read a file and return its contents.

    Args:
        path:       File path. Examples: "~/notes.txt", "/etc/hosts", "~/code/app.py"
        start_line: First line to return (1 = beginning). Default: 1.
        end_line:   Last line to return (0 = read everything). Default: 0.

    Returns:
        JSON with path, size_bytes, line_count, and the file content string.
    """
    try:
        fp = Path(_expand(path))
        if not fp.exists():
            return _ok({"error": f"File not found: {path}"})
        content = fp.read_text(errors="replace")
        if start_line > 1 or end_line > 0:
            lines = content.splitlines(keepends=True)
            content = "".join(lines[start_line - 1: end_line or None])
        return _ok({
            "path": str(fp),
            "size_bytes": fp.stat().st_size,
            "line_count": content.count("\n") + 1,
            "content": content,
        })
    except Exception as e:
        return _ok({"error": str(e)})


@mcp.tool()
def write_file(path: str, content: str, mode: str = "overwrite") -> str:
    """
    Write text to a file.

    Args:
        path:    File path. Example: "~/Desktop/notes.txt", "~/code/main.py"
                 Parent directories are created automatically.
        content: Text to write.
        mode:    "overwrite" (replace entire file) or "append" (add to end).

    Returns:
        JSON with success, path, and bytes_written.
    """
    try:
        fp = Path(_expand(path))
        fp.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with open(fp, "a", encoding="utf-8") as f:
                f.write(content)
        else:
            fp.write_text(content, encoding="utf-8")
        return _ok({"success": True, "path": str(fp), "bytes_written": len(content.encode())})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def list_directory(path: str = "~", show_hidden: bool = False) -> str:
    """
    List contents of a directory.

    Args:
        path:        Directory path. Default: home (~).
        show_hidden: Include files starting with "." (dotfiles). Default: False.

    Returns:
        JSON with item count and list of {name, type, size_bytes, modified}.
    """
    try:
        dp = Path(_expand(path))
        if not dp.is_dir():
            return _ok({"error": f"Not a directory: {path}"})
        items = []
        for e in sorted(dp.iterdir(), key=lambda x: (x.is_file(), x.name.lower())):
            if not show_hidden and e.name.startswith("."):
                continue
            st = e.stat()
            items.append({
                "name": e.name,
                "type": "dir" if e.is_dir() else "file",
                "size_bytes": st.st_size if e.is_file() else None,
                "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "path": str(e),
            })
        return _ok({"path": str(dp), "count": len(items), "items": items})
    except Exception as e:
        return _ok({"error": str(e)})


@mcp.tool()
def create_directory(path: str) -> str:
    """
    Create a directory (including all parent folders).

    Args:
        path: Directory path to create. Example: "~/projects/myapp/src"

    Returns:
        JSON with success and absolute path created.
    """
    try:
        p = Path(_expand(path))
        p.mkdir(parents=True, exist_ok=True)
        return _ok({"success": True, "path": str(p)})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def delete_path(path: str, recursive: bool = False) -> str:
    """
    Delete a file or directory.

    Args:
        path:      Path to delete. Example: "~/temp/old_file.txt"
        recursive: Set True to delete a non-empty directory. Default: False.

    Returns:
        JSON with success and the deleted path.
    """
    try:
        p = Path(_expand(path))
        if not p.exists():
            return _ok({"error": "Path does not exist."})
        if p.is_dir():
            shutil.rmtree(p) if recursive else p.rmdir()
        else:
            p.unlink()
        return _ok({"success": True, "deleted": str(p)})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def move_path(source: str, destination: str) -> str:
    """
    Move or rename a file or directory.

    Args:
        source:      Current path. Example: "~/Desktop/old_name.txt"
        destination: New path.  Example: "~/Documents/new_name.txt"

    Returns:
        JSON with success, from, and to paths.
    """
    try:
        src, dst = Path(_expand(source)), Path(_expand(destination))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return _ok({"success": True, "from": str(src), "to": str(dst)})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def copy_path(source: str, destination: str) -> str:
    """
    Copy a file or directory.

    Args:
        source:      Path to copy from. Example: "~/template.py"
        destination: Path to copy to.   Example: "~/projects/app/main.py"

    Returns:
        JSON with success, from, and to paths.
    """
    try:
        src, dst = Path(_expand(source)), Path(_expand(destination))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(str(src), str(dst)) if src.is_dir() else shutil.copy2(str(src), str(dst))
        return _ok({"success": True, "from": str(src), "to": str(dst)})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def find_files(directory: str = "~", pattern: str = "*.py", max_results: int = 100) -> str:
    """
    Search for files matching a glob pattern in a directory tree.

    Args:
        directory:   Root directory to search. Default: ~
        pattern:     Glob pattern. Examples:
                       "*.py"       → all Python files
                       "**/*.js"    → all JS files in any subfolder
                       "config*"    → files starting with "config"
                       "*.{ts,tsx}" → TypeScript files
        max_results: Stop after this many results. Default: 100.

    Returns:
        JSON with count and list of matching paths.
    """
    try:
        dp = Path(_expand(directory))
        results = [str(p) for p in list(dp.rglob(pattern))[:max_results]]
        return _ok({"directory": str(dp), "pattern": pattern, "count": len(results), "paths": results})
    except Exception as e:
        return _ok({"error": str(e)})


@mcp.tool()
def search_in_files(directory: str, query: str, file_pattern: str = "*.py", max_results: int = 50) -> str:
    """
    Search for text inside files (like VS Code's "Find in Files").

    Args:
        directory:    Directory to search in. Example: "~/myproject"
        query:        Text to find. Example: "def authenticate", "import React", "TODO"
        file_pattern: Which files to search. Examples: "*.py", "*.js", "*.md"
        max_results:  Max number of line matches to return. Default: 50.

    Returns:
        JSON with list of {file, line_number, line_content} matches.
    """
    cmd = (
        f"grep -rn -i --include={json.dumps(file_pattern)} "
        f"{json.dumps(query)} {json.dumps(_expand(directory))} "
        f"| head -{max_results}"
    )
    r = _sh(cmd)
    matches = []
    for line in r["stdout"].splitlines():
        parts = line.split(":", 2)
        if len(parts) >= 3:
            matches.append({"file": parts[0], "line": parts[1], "content": parts[2]})
    return _ok({"query": query, "count": len(matches), "matches": matches})


# ══════════════════════════════════════════════════════════════════
# 3. APPLICATIONS
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def launch_app(app_name: str) -> str:
    """
    Launch or activate (bring to front) a macOS application.

    Args:
        app_name: App name as it appears in /Applications.
                  Examples: "Safari", "Google Chrome", "Terminal",
                  "Finder", "Xcode", "Visual Studio Code", "Slack",
                  "LM Studio", "iTerm", "Notes", "Mail", "Calendar"

    Returns:
        JSON with success and app name.
    """
    r = _osa(f'tell application "{app_name}" to activate')
    if r["success"] or r["returncode"] == 0:
        return _ok({"success": True, "app": app_name})
    r2 = _sh(f"open -a {json.dumps(app_name)}")
    return _ok({"success": r2["success"], "app": app_name, "stderr": r2["stderr"]})


@mcp.tool()
def quit_app(app_name: str, force: bool = False) -> str:
    """
    Quit a macOS application.

    Args:
        app_name: App name. Examples: "Safari", "Google Chrome", "Slack"
        force:    True = force-kill immediately. False = ask it to quit gracefully.

    Returns:
        JSON with success and app name.
    """
    if force:
        r = _sh(f"pkill -9 -f {json.dumps(app_name)}")
    else:
        r = _osa(f'tell application "{app_name}" to quit')
    return _ok({"success": r["success"] or r["returncode"] == 0, "app": app_name})


@mcp.tool()
def list_running_apps() -> str:
    """
    List all currently running macOS GUI applications.

    Returns:
        JSON with list of app names.
    """
    r = _osa(
        'tell application "System Events" to '
        'return name of every process where background only is false'
    )
    if r["returncode"] == 0:
        apps = sorted(set(a.strip() for a in r["stdout"].split(",") if a.strip()))
        return _ok({"count": len(apps), "apps": apps})
    r2 = _sh("osascript -e 'tell app \"System Events\" to get name of processes'")
    return _ok({"output": r2["stdout"]})


@mcp.tool()
def focus_app(app_name: str) -> str:
    """
    Bring an application window to the front (make it active).

    Args:
        app_name: App name. Example: "Google Chrome", "Terminal", "Finder"

    Returns:
        JSON with success.
    """
    r = _osa(f'tell application "{app_name}" to activate')
    return _ok({"success": r["returncode"] == 0, "app": app_name})


@mcp.tool()
def run_applescript(script: str) -> str:
    """
    Execute raw AppleScript code for advanced macOS automation.

    Use this for anything not covered by other tools.

    Args:
        script: Valid AppleScript code. Examples:
                  'tell application "Finder" to return name of items of desktop'
                  'display notification "Done!" with title "Agent"'
                  'tell application "Music" to play'
                  'tell application "System Events" to keystroke "c" using command down'

    Returns:
        JSON with the AppleScript result and success status.
    """
    r = _osa(script)
    return _ok({"result": r["stdout"].strip(), "success": r["returncode"] == 0, "stderr": r["stderr"]})


@mcp.tool()
def get_active_app() -> str:
    """
    Get the name of the currently focused (frontmost) application.

    Returns:
        JSON with the app name currently in focus.
    """
    r = _osa(
        'tell application "System Events" to return '
        'name of first process where it is frontmost'
    )
    return _ok({"active_app": r["stdout"].strip(), "success": r["returncode"] == 0})


@mcp.tool()
def manage_window(app_name: str, action: str, x: int = 0, y: int = 0, width: int = 1280, height: int = 800) -> str:
    """
    Resize, move, or control a window of an application.

    Args:
        app_name: App name. Example: "Google Chrome", "Terminal"
        action:   What to do:
                    "minimize"   — minimize to dock
                    "fullscreen" — make fullscreen
                    "resize"     — set size to width×height at position x,y
                    "move"       — move window to position x,y
                    "close"      — close the window
        x, y:     Window top-left position in pixels (for resize/move).
        width:    Window width in pixels (for resize). Default: 1280.
        height:   Window height in pixels (for resize). Default: 800.

    Returns:
        JSON with success and action performed.
    """
    scripts = {
        "minimize": f'tell application "{app_name}" to set miniaturized of window 1 to true',
        "fullscreen": (
            f'tell application "System Events" to tell process "{app_name}" '
            'to set value of attribute "AXFullScreen" of window 1 to true'
        ),
        "resize": (
            f'tell application "{app_name}" to set bounds of window 1 '
            f'to {{{x}, {y}, {x + width}, {y + height}}}'
        ),
        "move": f'tell application "{app_name}" to set position of window 1 to {{{x}, {y}}}',
        "close": f'tell application "{app_name}" to close window 1',
    }
    script = scripts.get(action)
    if not script:
        return _ok({"error": f"Unknown action '{action}'. Choose: minimize/fullscreen/resize/move/close"})
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "app": app_name, "action": action})


# ══════════════════════════════════════════════════════════════════
# 4. BROWSER
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def open_url(url: str, browser: str = "default") -> str:
    """
    Open a URL in a web browser.

    Args:
        url:     Full URL. Example: "https://github.com", "https://localhost:3000"
        browser: Which browser to use:
                   "default"  — use the Mac's default browser
                   "chrome"   — Google Chrome
                   "safari"   — Safari
                   "firefox"  — Firefox
                   "arc"      — Arc browser
                   "brave"    — Brave

    Returns:
        JSON with success and url.
    """
    browser_apps = {
        "chrome": "Google Chrome", "safari": "Safari",
        "firefox": "Firefox", "arc": "Arc", "brave": "Brave Browser",
    }
    if browser == "default":
        r = _sh(f"open {json.dumps(url)}")
        return _ok({"success": r["success"], "url": url})
    app = browser_apps.get(browser.lower(), browser)
    r = _osa(f'tell application "{app}" to open location "{url}"')
    if r["returncode"] == 0:
        _osa(f'tell application "{app}" to activate')
        return _ok({"success": True, "url": url, "browser": app})
    return _ok({"error": r["stderr"], "success": False})


@mcp.tool()
def chrome(action: str, value: str = "") -> str:
    """
    Control Google Chrome browser.

    Args:
        action: What to do:
                  "get_url"     — get current tab URL
                  "get_title"   — get current tab title
                  "navigate"    — go to URL (value = "https://...")
                  "new_tab"     — open URL in new tab (value = "https://...")
                  "close_tab"   — close current tab
                  "reload"      — refresh current page
                  "back"        — navigate back
                  "forward"     — navigate forward
                  "run_js"      — run JavaScript (value = JS code string)
                  "get_all_tabs"— list all open tab URLs
        value:  URL for navigate/new_tab, JS code for run_js.

    Returns:
        JSON with action result.
    """
    safe_val = value.replace('"', '\\"')
    scripts = {
        "get_url":      'tell application "Google Chrome" to return URL of active tab of front window',
        "get_title":    'tell application "Google Chrome" to return title of active tab of front window',
        "navigate":     f'tell application "Google Chrome" to set URL of active tab of front window to "{safe_val}"',
        "new_tab":      f'tell application "Google Chrome" to make new tab at end of tabs of front window with properties {{URL:"{safe_val}"}}',
        "close_tab":    'tell application "Google Chrome" to delete active tab of front window',
        "reload":       'tell application "Google Chrome" to reload active tab of front window',
        "back":         'tell application "Google Chrome" to go back active tab of front window',
        "forward":      'tell application "Google Chrome" to go forward active tab of front window',
        "run_js":       f'tell application "Google Chrome" to execute active tab of front window javascript "{safe_val}"',
        "get_all_tabs": 'tell application "Google Chrome" to return URL of every tab of front window',
    }
    script = scripts.get(action)
    if not script:
        return _ok({"error": f"Unknown action: {action}", "valid_actions": list(scripts.keys())})
    r = _osa(script)
    return _ok({"action": action, "result": r["stdout"].strip(), "success": r["returncode"] == 0, "stderr": r["stderr"]})


@mcp.tool()
def safari(action: str, value: str = "") -> str:
    """
    Control Safari browser.

    Args:
        action: What to do:
                  "get_url"   — get current page URL
                  "get_title" — get current page title
                  "navigate"  — go to URL (value = "https://...")
                  "reload"    — refresh page
                  "run_js"    — run JavaScript in page (value = JS code)
        value:  URL for navigate, JS code for run_js.

    Returns:
        JSON with action result.
    """
    safe_val = value.replace('"', '\\"')
    scripts = {
        "get_url":   'tell application "Safari" to return URL of front document',
        "get_title": 'tell application "Safari" to return name of front document',
        "navigate":  f'tell application "Safari" to set URL of front document to "{safe_val}"',
        "reload":    'tell application "Safari" to do JavaScript "location.reload()" in front document',
        "run_js":    f'tell application "Safari" to do JavaScript "{safe_val}" in front document',
    }
    script = scripts.get(action)
    if not script:
        return _ok({"error": f"Unknown action: {action}", "valid_actions": list(scripts.keys())})
    r = _osa(script)
    return _ok({"action": action, "result": r["stdout"].strip(), "success": r["returncode"] == 0})


# ══════════════════════════════════════════════════════════════════
# 5. SCREEN / MOUSE / KEYBOARD
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def screenshot(save_to: str = "", region: str = "") -> str:
    """
    Take a screenshot of the screen (or part of it).

    Args:
        save_to: Optional file path to save the image.
                 Example: "~/Desktop/screen.png"
                 Leave empty to return base64 only (no file saved).
        region:  Optional screen area: "x,y,width,height" in pixels.
                 Example: "0,0,1440,900"  (top-left 1440×900 area)
                 Leave empty for full screen.

    Returns:
        JSON with:
          - base64: base64-encoded PNG (for vision models to view)
          - mime_type: "image/png"
          - path: saved file path (or empty)
    """
    try:
        out = _expand(save_to) if save_to else tempfile.mktemp(suffix=".png", dir="/tmp")
        cmd = ["screencapture", "-x"]
        if region:
            parts = [p.strip() for p in region.split(",")]
            if len(parts) == 4:
                cmd += ["-R", ",".join(parts)]
        cmd.append(out)
        subprocess.run(cmd, check=True)
        with open(out, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        result = {"success": True, "base64": b64, "mime_type": "image/png", "path": out if save_to else ""}
        if not save_to:
            os.unlink(out)
        return _ok({k: v for k, v in result.items()})
    except Exception as e:
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def mouse_click(x: int, y: int, button: str = "left", double_click: bool = False) -> str:
    """
    Click the mouse at a specific screen position.

    Args:
        x:            Horizontal pixel position (0 = left edge of screen).
        y:            Vertical pixel position (0 = top edge of screen).
        button:       "left" (default), "right", or "middle".
        double_click: True for double-click. Default: False.

    Returns:
        JSON with success and coordinates used.
    """
    if CLICLICK:
        action = "dc" if double_click else ("rc" if button == "right" else "c")
        r = subprocess.run([CLICLICK, f"{action}:{x},{y}"], capture_output=True)
        return _ok({"success": r.returncode == 0, "x": x, "y": y, "method": "cliclick"})
    # AppleScript fallback
    if double_click:
        script = (
            f'tell application "System Events"\n'
            f'  click at {{{x}, {y}}}\n'
            f'  click at {{{x}, {y}}}\n'
            f'end tell'
        )
    elif button == "right":
        script = f'tell application "System Events" to right click at {{{x}, {y}}}'
    else:
        script = f'tell application "System Events" to click at {{{x}, {y}}}'
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "x": x, "y": y, "method": "applescript"})


@mcp.tool()
def mouse_move(x: int, y: int) -> str:
    """
    Move the mouse cursor to a screen position (without clicking).

    Args:
        x: Horizontal pixel position.
        y: Vertical pixel position.

    Returns:
        JSON with success.
    """
    if CLICLICK:
        r = subprocess.run([CLICLICK, f"m:{x},{y}"], capture_output=True)
        return _ok({"success": r.returncode == 0, "x": x, "y": y})
    r = _osa(f'tell application "System Events" to set the mouse location to {{{x}, {y}}}')
    return _ok({"success": r["returncode"] == 0, "x": x, "y": y})


@mcp.tool()
def keyboard_type(text: str) -> str:
    """
    Type text as if typing on the keyboard (sends characters to the focused app).

    Tip: First use focus_app or mouse_click to make sure the right app is active.

    Args:
        text: Text to type. Example: "Hello World!", "console.log('hi')"

    Returns:
        JSON with success.
    """
    if CLICLICK:
        r = subprocess.run([CLICLICK, f"t:{text}"], capture_output=True)
        if r.returncode == 0:
            return _ok({"success": True, "method": "cliclick"})
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    r = _osa(f'tell application "System Events" to keystroke "{escaped}"')
    return _ok({"success": r["returncode"] == 0, "method": "applescript"})


@mcp.tool()
def keyboard_shortcut(key: str, modifiers: list = None) -> str:
    """
    Press a keyboard shortcut or special key.

    Args:
        key:       The main key to press. Can be:
                     A character: "a", "c", "v", "z", "s", "1", etc.
                     A special key name: "return", "enter", "tab", "escape",
                       "space", "delete", "backspace", "up", "down", "left",
                       "right", "home", "end", "pageup", "pagedown",
                       "f1" through "f12"
        modifiers: List of modifier keys to hold. Options:
                     "cmd" or "command"
                     "opt" or "option" or "alt"
                     "ctrl" or "control"
                     "shift"

    Common shortcuts:
        keyboard_shortcut("c", ["cmd"])          → Copy
        keyboard_shortcut("v", ["cmd"])          → Paste
        keyboard_shortcut("z", ["cmd"])          → Undo
        keyboard_shortcut("z", ["cmd","shift"])  → Redo
        keyboard_shortcut("a", ["cmd"])          → Select All
        keyboard_shortcut("s", ["cmd"])          → Save
        keyboard_shortcut("w", ["cmd"])          → Close window
        keyboard_shortcut("t", ["cmd"])          → New tab (Chrome/Safari)
        keyboard_shortcut("return")              → Press Enter
        keyboard_shortcut("escape")             → Press Escape
        keyboard_shortcut("tab")                → Press Tab

    Returns:
        JSON with success, key, and modifiers used.
    """
    mods = [m.lower() for m in (modifiers or [])]
    as_mods = [_MOD_MAP[m] for m in mods if m in _MOD_MAP]

    k_lower = key.lower()
    if k_lower in _KEY_CODES:
        code = _KEY_CODES[k_lower]
        if as_mods:
            mod_str = "{" + ", ".join(as_mods) + "}"
            script = f'tell application "System Events" to key code {code} using {mod_str}'
        else:
            script = f'tell application "System Events" to key code {code}'
    else:
        # Regular character key
        escaped = key.replace('"', '\\"')
        if as_mods:
            mod_str = "{" + ", ".join(as_mods) + "}"
            script = f'tell application "System Events" to keystroke "{escaped}" using {mod_str}'
        else:
            script = f'tell application "System Events" to keystroke "{escaped}"'

    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "key": key, "modifiers": mods})


@mcp.tool()
def scroll_at(x: int, y: int, direction: str = "down", amount: int = 3) -> str:
    """
    Scroll the mouse wheel at a screen position.

    Args:
        x:         Horizontal pixel position to scroll at.
        y:         Vertical pixel position to scroll at.
        direction: "up" or "down". Default: "down".
        amount:    How much to scroll (lines). Default: 3.

    Returns:
        JSON with success.
    """
    if CLICLICK:
        action = f"su" if direction == "up" else "sd"
        r = subprocess.run([CLICLICK, f"{action}:{amount}:{x},{y}"], capture_output=True)
        if r.returncode == 0:
            return _ok({"success": True, "method": "cliclick"})
    # Python fallback via osascript scroll simulation
    delta = amount if direction == "up" else -amount
    script = (
        f'tell application "System Events"\n'
        f'    set theTarget to item 1 of (every scroll area of front window)\n'
        f'    scroll theTarget by {delta}\n'
        f'end tell'
    )
    r = _osa(script)
    return _ok({"success": True, "direction": direction, "amount": amount})


@mcp.tool()
def get_screen_info() -> str:
    """
    Get screen resolution and display information.

    Returns:
        JSON with screen width, height, and display count.
    """
    r = _sh("system_profiler SPDisplaysDataType | grep -E 'Resolution|Retina'")
    r2 = _osa(
        'tell application "Finder" to get bounds of window of desktop'
    )
    return _ok({
        "display_info": r["stdout"].strip(),
        "finder_bounds": r2["stdout"].strip(),
    })


# ══════════════════════════════════════════════════════════════════
# 6. CLIPBOARD
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def clipboard_get() -> str:
    """
    Get the current clipboard (paste buffer) content.

    Returns:
        JSON with the clipboard text and its length.
    """
    r = subprocess.run(["pbpaste"], capture_output=True, text=True)
    return _ok({"content": r.stdout, "length": len(r.stdout), "success": True})


@mcp.tool()
def clipboard_set(text: str) -> str:
    """
    Put text onto the clipboard (so it can be pasted with Cmd+V).

    Args:
        text: Text to copy to clipboard.

    Returns:
        JSON with success.
    """
    r = subprocess.run(["pbcopy"], input=text, capture_output=True, text=True)
    return _ok({"success": r.returncode == 0, "length": len(text)})


# ══════════════════════════════════════════════════════════════════
# 7. SYSTEM
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def system_info() -> str:
    """
    Get Mac system information: CPU, RAM, disk, battery, macOS version.

    Returns:
        JSON with all system stats.
    """
    info: dict = {}
    if HAS_PSUTIL:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        info["cpu_percent"] = cpu
        info["cpu_cores"] = psutil.cpu_count()
        info["memory"] = {
            "total_gb": round(mem.total / 1e9, 2),
            "used_gb": round(mem.used / 1e9, 2),
            "free_gb": round(mem.available / 1e9, 2),
            "percent": mem.percent,
        }
        info["disk"] = {
            "total_gb": round(disk.total / 1e9, 2),
            "used_gb": round(disk.used / 1e9, 2),
            "free_gb": round(disk.free / 1e9, 2),
            "percent": disk.percent,
        }
        bat = psutil.sensors_battery()
        if bat:
            info["battery"] = {"percent": bat.percent, "charging": bat.power_plugged}
    info["macos"] = _sh("sw_vers")["stdout"].strip()
    info["hostname"] = _sh("hostname")["stdout"].strip()
    info["uptime"] = _sh("uptime")["stdout"].strip()
    return _ok(info)


@mcp.tool()
def send_notification(title: str, message: str, subtitle: str = "") -> str:
    """
    Send a macOS notification (shows in the top-right corner).

    Args:
        title:    Bold title text. Example: "Build Complete"
        message:  Body text.      Example: "All tests passed."
        subtitle: Optional smaller subtitle line.

    Returns:
        JSON with success.
    """
    sub = f'subtitle "{subtitle}"' if subtitle else ""
    script = f'display notification "{message}" with title "{title}" {sub} sound name "default"'
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0})


@mcp.tool()
def open_file(file_path: str, with_app: str = "") -> str:
    """
    Open a file with its default application (or a specific app).

    Args:
        file_path: Path to file. Example: "~/report.pdf", "~/code/app.py"
        with_app:  Optional app to open with. Example: "VS Code", "TextEdit", "Preview"
                   Leave empty to use the default app for that file type.

    Returns:
        JSON with success.
    """
    path = _expand(file_path)
    cmd = f"open -a {json.dumps(with_app)} {json.dumps(path)}" if with_app else f"open {json.dumps(path)}"
    r = _sh(cmd)
    return _ok({"success": r["success"], "path": path, "app": with_app or "default"})


@mcp.tool()
def set_volume(level: int) -> str:
    """
    Set the Mac's audio output volume.

    Args:
        level: Volume level 0–100. 0 = mute, 100 = max.

    Returns:
        JSON with success and new volume level.
    """
    level = max(0, min(100, level))
    r = _osa(f"set volume output volume {level}")
    return _ok({"success": r["returncode"] == 0, "volume": level})


@mcp.tool()
def get_volume() -> str:
    """
    Get the Mac's current audio volume level (0–100).

    Returns:
        JSON with volume level and mute status.
    """
    r = _osa("output volume of (get volume settings)")
    r2 = _osa("output muted of (get volume settings)")
    return _ok({"volume": r["stdout"].strip(), "muted": r2["stdout"].strip()})


@mcp.tool()
def show_dialog(message: str, title: str = "MacStudio Commander", buttons: list = None) -> str:
    """
    Show a dialog popup on screen and return which button the user clicked.

    Args:
        message: Message text to show. Example: "Are you sure you want to delete?"
        title:   Window title.         Example: "Confirm"
        buttons: List of button labels. Example: ["Cancel", "Delete"]
                 Default: ["OK"]

    Returns:
        JSON with button_clicked (the label of the button the user pressed).
    """
    btns = buttons or ["OK"]
    btn_str = "{" + ", ".join(f'"{b}"' for b in btns) + "}"
    script = (
        f'set r to display dialog "{message}" with title "{title}" '
        f'buttons {btn_str} default button "{btns[-1]}"\n'
        f'return button returned of r'
    )
    r = _osa(script)
    return _ok({"button_clicked": r["stdout"].strip(), "success": r["returncode"] == 0})


@mcp.tool()
def get_input(prompt: str, title: str = "Input", default_value: str = "") -> str:
    """
    Show an input dialog and get text from the user.

    Args:
        prompt:        Prompt label shown to user. Example: "Enter your name:"
        title:         Dialog window title.
        default_value: Pre-filled text in the text field.

    Returns:
        JSON with input (what the user typed) and success.
    """
    script = (
        f'set r to display dialog "{prompt}" with title "{title}" '
        f'default answer "{default_value}"\n'
        f'return text returned of r'
    )
    r = _osa(script)
    return _ok({"input": r["stdout"].strip(), "success": r["returncode"] == 0})


# ══════════════════════════════════════════════════════════════════
# 8. DEVELOPMENT TOOLS
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def git(repo_path: str, subcommand: str, args: str = "") -> str:
    """
    Run a git command inside a repository.

    Args:
        repo_path:  Path to the git repository. Example: "~/projects/myapp"
        subcommand: Git subcommand. Examples: "status", "log", "diff", "add .",
                    "commit", "push", "pull", "branch", "checkout", "clone"
        args:       Extra arguments string. Examples:
                      "--oneline -10"   (for log)
                      '-m "fix: bug"'   (for commit)
                      "origin main"     (for push)

    Returns:
        JSON with stdout, stderr, returncode, success.
    """
    cwd = _expand(repo_path)
    r = _sh(f"git {subcommand} {args}".strip(), cwd=cwd, timeout=60)
    r["repo"] = cwd
    r["command"] = f"git {subcommand} {args}".strip()
    return _ok(r)


@mcp.tool()
def npm(project_path: str, command: str, args: str = "") -> str:
    """
    Run npm (Node.js package manager) commands.

    Args:
        project_path: Path to Node.js project. Example: "~/projects/myapp"
        command:      npm command. Examples:
                        "install"          — install all packages
                        "install express"  — install a specific package
                        "run dev"          — run the dev server
                        "run build"        — build for production
                        "test"             — run tests
                        "list"             — list installed packages
        args:         Extra arguments string.

    Returns:
        JSON with stdout, stderr, returncode, success.
    """
    cwd = _expand(project_path)
    r = _sh(f"npm {command} {args}".strip(), cwd=cwd, timeout=180)
    r["command"] = f"npm {command} {args}".strip()
    return _ok(r)


@mcp.tool()
def install_package(package: str, manager: str = "pip") -> str:
    """
    Install a software package.

    Args:
        package: Package name(s). Example: "requests", "pandas numpy", "express lodash"
        manager: Package manager to use:
                   "pip"   — Python packages (pip install)
                   "pip3"  — Python 3 packages
                   "brew"  — macOS apps & CLI tools (brew install)
                   "npm"   — Node.js packages (npm install -g)
                   "yarn"  — Node.js via Yarn (yarn global add)
                   "cargo" — Rust packages
                   "gem"   — Ruby gems

    Returns:
        JSON with stdout, stderr, returncode, success.
    """
    cmds = {
        "pip": f"pip install {package}",
        "pip3": f"pip3 install {package}",
        "brew": f"brew install {package}",
        "npm": f"npm install -g {package}",
        "yarn": f"yarn global add {package}",
        "cargo": f"cargo install {package}",
        "gem": f"gem install {package}",
    }
    cmd = cmds.get(manager)
    if not cmd:
        return _ok({"error": f"Unknown manager: {manager}. Use: pip/pip3/brew/npm/yarn/cargo/gem"})
    r = _sh(cmd, timeout=180)
    r["command"] = cmd
    return _ok(r)


# ══════════════════════════════════════════════════════════════════
# 9. LM STUDIO
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def lm_studio(endpoint: str = "/v1/models", method: str = "GET", body: str = "") -> str:
    """
    Call the LM Studio local API (runs at http://localhost:1234).

    Args:
        endpoint: API endpoint path. Examples:
                    "/v1/models"            — list available models
                    "/v1/chat/completions"  — chat with a model
        method:   "GET" or "POST". Default: "GET"
        body:     JSON body for POST requests. Example:
                    '{"model": "llama-3", "messages": [{"role":"user","content":"Hi"}]}'

    Returns:
        JSON response from LM Studio.
    """
    url = f"http://localhost:1234{endpoint}"
    if method.upper() == "GET":
        r = _sh(f'curl -s "{url}" -H "Content-Type: application/json"', timeout=30)
    else:
        safe_body = body.replace("'", "'\\''")
        r = _sh(
            f"curl -s -X POST '{url}' -H 'Content-Type: application/json' -d '{safe_body}'",
            timeout=60,
        )
    try:
        return json.dumps(json.loads(r["stdout"]), indent=2)
    except Exception:
        return _ok({"raw": r["stdout"], "stderr": r["stderr"], "success": r["success"]})


# ══════════════════════════════════════════════════════════════════
# 10. QUICK ACTIONS (helper for small models)
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def quick_action(action: str) -> str:
    """
    Run a common macOS action with a single word — great for quick tasks.

    Args:
        action: One of:
          "lock"          — lock the screen
          "sleep"         — put Mac to sleep
          "show_desktop"  — hide all windows, show desktop
          "screenshot"    — take full-screen screenshot to ~/Desktop/screenshot.png
          "empty_trash"   — empty the Trash
          "wifi_on"       — turn WiFi on
          "wifi_off"      — turn WiFi off
          "volume_up"     — increase volume by 10
          "volume_down"   — decrease volume by 10
          "mute"          — mute audio
          "dark_mode"     — switch to Dark Mode
          "light_mode"    — switch to Light Mode
          "copy"          — simulate Cmd+C (copy selection)
          "paste"         — simulate Cmd+V (paste clipboard)
          "undo"          — simulate Cmd+Z
          "redo"          — simulate Cmd+Shift+Z
          "select_all"    — simulate Cmd+A
          "save"          — simulate Cmd+S
          "new_window"    — simulate Cmd+N
          "close_window"  — simulate Cmd+W
          "find"          — simulate Cmd+F (open Find)
          "quit_app"      — simulate Cmd+Q (quit active app)

    Returns:
        JSON with success and action performed.
    """
    shortcuts = {
        "copy":          ("keystroke", "c", ["command down"]),
        "paste":         ("keystroke", "v", ["command down"]),
        "undo":          ("keystroke", "z", ["command down"]),
        "redo":          ("keystroke", "z", ["command down", "shift down"]),
        "select_all":    ("keystroke", "a", ["command down"]),
        "save":          ("keystroke", "s", ["command down"]),
        "new_window":    ("keystroke", "n", ["command down"]),
        "close_window":  ("keystroke", "w", ["command down"]),
        "find":          ("keystroke", "f", ["command down"]),
        "quit_app":      ("keystroke", "q", ["command down"]),
    }

    special = {
        "lock":         'tell application "System Events" to keystroke "q" using {control down, command down}',
        "sleep":        'tell application "System Events" to sleep',
        "show_desktop": 'tell application "Finder" to set collapsed of windows to true',
        "screenshot":   None,  # handled below
        "empty_trash":  'tell application "Finder" to empty trash',
        "wifi_on":      None,
        "wifi_off":     None,
        "volume_up":    None,
        "volume_down":  None,
        "mute":         "set volume with output muted",
        "dark_mode":    'tell application "System Events" to tell appearance preferences to set dark mode to true',
        "light_mode":   'tell application "System Events" to tell appearance preferences to set dark mode to false',
    }

    a = action.lower()

    if a == "screenshot":
        path = os.path.expanduser("~/Desktop/screenshot.png")
        subprocess.run(["screencapture", "-x", path])
        return _ok({"success": True, "action": a, "saved_to": path})

    if a == "wifi_on":
        r = _sh("networksetup -setairportpower en0 on")
        return _ok({"success": r["success"], "action": a})
    if a == "wifi_off":
        r = _sh("networksetup -setairportpower en0 off")
        return _ok({"success": r["success"], "action": a})

    if a == "volume_up":
        cur = _osa("output volume of (get volume settings)")["stdout"].strip()
        try:
            new_vol = min(100, int(cur) + 10)
        except ValueError:
            new_vol = 60
        r = _osa(f"set volume output volume {new_vol}")
        return _ok({"success": r["returncode"] == 0, "action": a, "volume": new_vol})

    if a == "volume_down":
        cur = _osa("output volume of (get volume settings)")["stdout"].strip()
        try:
            new_vol = max(0, int(cur) - 10)
        except ValueError:
            new_vol = 40
        r = _osa(f"set volume output volume {new_vol}")
        return _ok({"success": r["returncode"] == 0, "action": a, "volume": new_vol})

    if a in special:
        script = special[a]
        if script:
            r = _osa(script)
            return _ok({"success": r["returncode"] == 0, "action": a})

    if a in shortcuts:
        kind, key, mods = shortcuts[a]
        mod_str = "{" + ", ".join(mods) + "}"
        script = f'tell application "System Events" to {kind} "{key}" using {mod_str}'
        r = _osa(script)
        return _ok({"success": r["returncode"] == 0, "action": a})

    valid = sorted(list(shortcuts.keys()) + list(special.keys()))
    return _ok({"error": f"Unknown action: '{action}'", "valid_actions": valid})


@mcp.tool()
def list_tools() -> str:
    """
    List all available MacStudio Commander tools with short descriptions.

    Use this when you're not sure which tool to use for a task.

    Returns:
        JSON with all tool names and one-line descriptions.
    """
    tools = {
        "TERMINAL": {
            "run_command":            "Run any shell command (most powerful tool)",
            "run_python":             "Execute Python code",
            "list_processes":         "List running processes",
            "kill_process":           "Stop a process by PID or name",
            "start_background_process": "Start a process in the background",
        },
        "FILES": {
            "read_file":       "Read file contents",
            "write_file":      "Write/create a file",
            "list_directory":  "List folder contents",
            "create_directory":"Create a folder",
            "delete_path":     "Delete a file or folder",
            "move_path":       "Move or rename file/folder",
            "copy_path":       "Copy file or folder",
            "find_files":      "Search for files by glob pattern",
            "search_in_files": "Find text inside files (grep)",
        },
        "APPS": {
            "launch_app":      "Open/activate a Mac app",
            "quit_app":        "Quit an app",
            "list_running_apps":"See all open apps",
            "focus_app":       "Bring app to front",
            "get_active_app":  "See which app is currently focused",
            "manage_window":   "Resize/move/minimize/close a window",
            "run_applescript": "Run raw AppleScript for advanced automation",
        },
        "BROWSER": {
            "open_url": "Open a URL in any browser",
            "chrome":   "Control Google Chrome (navigate, JS, tabs, etc.)",
            "safari":   "Control Safari browser",
        },
        "SCREEN/UI": {
            "screenshot":       "Take a screenshot",
            "mouse_click":      "Click at x,y coordinates",
            "mouse_move":       "Move mouse to x,y",
            "keyboard_type":    "Type text into the focused app",
            "keyboard_shortcut":"Press a key or shortcut (Cmd+C, Enter, etc.)",
            "scroll_at":        "Scroll up/down at a position",
            "get_screen_info":  "Get screen resolution",
        },
        "CLIPBOARD": {
            "clipboard_get": "Get clipboard content",
            "clipboard_set": "Copy text to clipboard",
        },
        "SYSTEM": {
            "system_info":       "CPU, RAM, disk, battery info",
            "send_notification": "Show a macOS notification",
            "open_file":         "Open file with default or specific app",
            "set_volume":        "Set audio volume (0-100)",
            "get_volume":        "Get current volume",
            "show_dialog":       "Show a popup dialog",
            "get_input":         "Ask user for text input via dialog",
        },
        "DEVELOPMENT": {
            "git":             "Run git commands",
            "npm":             "Run npm commands",
            "install_package": "Install pip/brew/npm/cargo packages",
        },
        "LM_STUDIO": {
            "lm_studio": "Call LM Studio API (list models, chat completions, etc.)",
        },
        "QUICK_ACTIONS": {
            "quick_action": "Single-word shortcuts: copy, paste, lock, screenshot, dark_mode, etc.",
            "list_tools":   "THIS tool — list all available tools",
        },
        "DOCKER": {
            "docker":          "Run any docker command (most powerful docker tool)",
            "docker_containers":"List containers (running or all)",
            "docker_images":   "List local docker images",
            "docker_logs":     "Get logs from a container",
            "docker_exec":     "Run a command inside a running container",
            "docker_compose":  "Run docker-compose commands (up, down, build, logs, ps)",
            "docker_stats":    "Show container CPU/RAM usage",
            "docker_build":    "Build an image from a Dockerfile",
            "docker_run":      "Start a new container",
            "docker_system":   "Docker system info, prune, disk usage",
        },
        "NETWORK": {
            "http_request":       "HTTP GET/POST/PUT/DELETE (curl wrapper)",
            "ping":               "Ping a host",
            "dns_lookup":         "DNS resolution for a hostname",
            "port_check":         "Check if a host:port is open",
            "network_interfaces": "List network interfaces and IP addresses",
            "wifi_info":          "WiFi network details (SSID, signal, etc.)",
            "traceroute":         "Trace network path to a host",
            "ssh_run":            "Run a command on a remote server via SSH",
        },
        "HOMEBREW": {
            "brew": "Run any Homebrew command (install/uninstall/list/update/services/cask/tap)",
        },
        "SYSTEM_EXTENDED": {
            "spotlight_search":   "Search files/apps via Spotlight (mdfind)",
            "defaults":           "Read/write macOS app preferences (defaults read/write)",
            "caffeinate":         "Prevent Mac from sleeping for N seconds",
            "disk_info":          "List disks, partitions, volumes (diskutil)",
            "eject_volume":       "Eject an external disk or volume",
            "run_shortcut":       "Run a macOS Shortcuts automation by name",
            "system_log":         "Read system/app logs from Console",
            "launchctl":          "Manage launchd services (start/stop/list/load/unload)",
            "cron_job":           "Add, list, or remove cron jobs",
            "open_system_settings": "Open a specific System Settings panel",
        },
        "FILE_EXTENDED": {
            "zip_create":    "Create a .zip archive from files/folders",
            "zip_extract":   "Extract a .zip archive",
            "tar":           "Create or extract .tar/.tar.gz archives",
            "file_checksum": "Compute MD5 or SHA256 hash of a file",
            "file_permissions": "Change file permissions (chmod) or owner (chown)",
            "symlink":       "Create a symbolic link",
            "file_metadata": "Get detailed file metadata (size, dates, kind via mdls)",
        },
        "MEDIA_AND_SPEECH": {
            "speak":            "Text-to-speech: Mac reads text aloud",
            "convert_image":    "Convert/resize images (sips — no extra tools needed)",
            "play_sound":       "Play an audio file",
            "screenshot_window":"Screenshot a specific app's window",
            "record_screen":    "Start or stop screen recording to a file",
        },
        "DEVELOPMENT_EXTENDED": {
            "python_venv":   "Create/activate/run commands in a Python virtualenv",
            "swift_run":     "Run a Swift script or Swift REPL command",
            "sqlite":        "Query a SQLite database file",
            "make":          "Run Makefile targets",
            "xcode_build":   "Build an Xcode project via xcodebuild",
            "pod":           "Run CocoaPods commands (pod install/update/init)",
            "code_format":   "Format code with black/prettier/swiftformat/gofmt",
            "env_file":      "Read or write .env files",
        },
        "COMMUNICATION": {
            "send_imessage":        "Send an iMessage/SMS to a contact",
            "send_email":           "Send an email via Mail.app",
            "create_note":          "Create a new note in Notes.app",
            "create_reminder":      "Create a reminder in Reminders.app",
            "create_calendar_event":"Create a calendar event in Calendar.app",
        },
        "ADVANCED_UI": {
            "drag_mouse":      "Click and drag from one screen position to another",
            "click_menu_item": "Click an item in the menu bar of an app",
            "window_list":     "List all open windows with their bounds/positions",
            "ui_elements":     "List accessibility UI elements of the frontmost app",
            "right_click_menu":"Right-click at coordinates and choose a context menu item",
        },
        "SERVICES_AND_DAEMONS": {
            "dock_manage":   "Add, remove, or rearrange Dock icons",
            "login_items":   "List, add, or remove Login Items (startup apps)",
            "plist":         "Read or write macOS .plist property list files",
            "keychain":      "Get or set passwords in the macOS Keychain",
        },
    }
    return _ok({"total_tools": sum(len(v) for v in tools.values()), "tools": tools})


# ══════════════════════════════════════════════════════════════════
# 11. DOCKER
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def docker(command: str, working_dir: str = "~", timeout_seconds: int = 120) -> str:
    """
    Run any Docker CLI command.

    This is the most flexible Docker tool — use it for anything.
    Docker Desktop must be running on the Mac.

    Args:
        command:         Full docker command after "docker".
                         Examples:
                           "ps -a"
                           "pull nginx:latest"
                           "run -d -p 8080:80 nginx"
                           "exec -it mycontainer bash"
                           "inspect mycontainer"
                           "network ls"
                           "volume ls"
                           "system df"
        working_dir:     Working directory (matters for docker build). Default: ~
        timeout_seconds: Kill command if it runs longer than this.

    Returns:
        JSON with stdout, stderr, returncode, success.
    """
    r = _sh(f"docker {command}", cwd=_expand(working_dir), timeout=timeout_seconds)
    return _ok(r)


@mcp.tool()
def docker_containers(show_all: bool = True) -> str:
    """
    List Docker containers.

    Args:
        show_all: True = show stopped containers too. False = only running. Default: True.

    Returns:
        JSON with list of containers: id, name, image, status, ports.
    """
    flag = "-a" if show_all else ""
    r = _sh(
        f'docker ps {flag} --format '
        '"{{{{.ID}}}}\\t{{{{.Names}}}}\\t{{{{.Image}}}}\\t{{{{.Status}}}}\\t{{{{.Ports}}}}"'
    )
    if not r["success"]:
        return _ok({"error": r["stderr"], "hint": "Is Docker Desktop running?"})
    containers = []
    for line in r["stdout"].strip().splitlines():
        if line:
            parts = line.split("\t")
            containers.append({
                "id": parts[0] if len(parts) > 0 else "",
                "name": parts[1] if len(parts) > 1 else "",
                "image": parts[2] if len(parts) > 2 else "",
                "status": parts[3] if len(parts) > 3 else "",
                "ports": parts[4] if len(parts) > 4 else "",
            })
    return _ok({"count": len(containers), "containers": containers})


@mcp.tool()
def docker_images(filter_name: str = "") -> str:
    """
    List local Docker images.

    Args:
        filter_name: Optional name filter. Example: "nginx", "python"

    Returns:
        JSON list of images: repository, tag, id, size, created.
    """
    r = _sh(
        'docker images --format '
        '"{{.Repository}}\\t{{.Tag}}\\t{{.ID}}\\t{{.Size}}\\t{{.CreatedSince}}"'
    )
    if not r["success"]:
        return _ok({"error": r["stderr"]})
    images = []
    for line in r["stdout"].strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 4:
            name = f"{parts[0]}:{parts[1]}"
            if filter_name and filter_name.lower() not in name.lower():
                continue
            images.append({"repository": parts[0], "tag": parts[1],
                           "id": parts[2], "size": parts[3],
                           "created": parts[4] if len(parts) > 4 else ""})
    return _ok({"count": len(images), "images": images})


@mcp.tool()
def docker_logs(container: str, tail: int = 100, follow: bool = False) -> str:
    """
    Get logs from a Docker container.

    Args:
        container: Container name or ID. Example: "my_app", "abc123"
        tail:      Number of recent lines to show. Default: 100. Use 0 for all.
        follow:    False = get current logs. True not supported (would block).

    Returns:
        JSON with container name and log output.
    """
    tail_flag = f"--tail {tail}" if tail > 0 else ""
    r = _sh(f"docker logs {tail_flag} {container} 2>&1", timeout=15)
    return _ok({"container": container, "logs": r["stdout"], "success": r["returncode"] == 0})


@mcp.tool()
def docker_exec(container: str, command: str) -> str:
    """
    Run a command inside a running Docker container.

    Args:
        container: Container name or ID. Example: "my_app"
        command:   Command to run inside. Examples:
                     "ls /app"
                     "cat /etc/hosts"
                     "python manage.py migrate"
                     "bash -c 'echo hello && pwd'"

    Returns:
        JSON with stdout, stderr, returncode.
    """
    r = _sh(f"docker exec {container} {command}", timeout=60)
    return _ok(r)


@mcp.tool()
def docker_compose(
    project_path: str,
    command: str,
    service: str = "",
    detach: bool = True,
) -> str:
    """
    Run docker compose commands in a project directory.

    Args:
        project_path: Directory containing docker-compose.yml. Example: "~/myapp"
        command:      Compose command. Examples:
                        "up"        — start all services
                        "down"      — stop and remove containers
                        "build"     — build images
                        "ps"        — list services
                        "logs"      — show logs
                        "pull"      — pull latest images
                        "restart"   — restart services
                        "stop"      — stop without removing
                        "exec web bash" — exec in a service
        service:      Optional: target a specific service. Example: "web", "db"
        detach:       For "up": run in background (-d). Default: True.

    Returns:
        JSON with stdout, stderr, success.
    """
    cwd = _expand(project_path)
    detach_flag = "-d" if detach and command.startswith("up") else ""
    svc = service or ""
    full = f"docker compose {command} {detach_flag} {svc}".strip()
    r = _sh(full, cwd=cwd, timeout=180)
    r["command"] = full
    return _ok(r)


@mcp.tool()
def docker_build(
    context_path: str,
    tag: str,
    dockerfile: str = "Dockerfile",
    build_args: str = "",
) -> str:
    """
    Build a Docker image from a Dockerfile.

    Args:
        context_path: Directory with Dockerfile (build context). Example: "~/myapp"
        tag:          Image name:tag. Example: "myapp:latest", "myapp:v1.2"
        dockerfile:   Dockerfile filename. Default: "Dockerfile"
        build_args:   Extra --build-arg flags. Example: "VERSION=1.0 ENV=prod"

    Returns:
        JSON with build output and success.
    """
    cwd = _expand(context_path)
    args_flags = " ".join(f"--build-arg {a}" for a in build_args.split() if "=" in a)
    cmd = f"docker build -t {tag} -f {dockerfile} {args_flags} ."
    r = _sh(cmd, cwd=cwd, timeout=600)
    r["command"] = cmd
    return _ok(r)


@mcp.tool()
def docker_run(
    image: str,
    name: str = "",
    ports: str = "",
    volumes: str = "",
    env_vars: str = "",
    command: str = "",
    detach: bool = True,
    remove_when_done: bool = False,
) -> str:
    """
    Start a new Docker container.

    Args:
        image:           Image to run. Example: "nginx:latest", "python:3.13", "postgres:16"
        name:            Container name. Example: "my_nginx" (leave empty for auto name)
        ports:           Port mappings, comma-separated. Example: "8080:80,443:443"
        volumes:         Volume mounts, comma-separated. Example: "~/data:/data,~/logs:/logs"
        env_vars:        Environment variables, comma-separated. Example: "DB_HOST=localhost,PORT=5432"
        command:         Override container command. Example: "python app.py"
        detach:          Run in background (-d). Default: True.
        remove_when_done:Auto-remove container when it exits (--rm). Default: False.

    Returns:
        JSON with container ID, name, and success.
    """
    flags = []
    if detach:
        flags.append("-d")
    if remove_when_done:
        flags.append("--rm")
    if name:
        flags.extend(["--name", name])
    for p in [x.strip() for x in ports.split(",") if x.strip()]:
        flags.extend(["-p", p])
    for v in [x.strip() for x in volumes.split(",") if x.strip()]:
        expanded = v.replace("~", os.path.expanduser("~"))
        flags.extend(["-v", expanded])
    for e in [x.strip() for x in env_vars.split(",") if x.strip()]:
        flags.extend(["-e", e])
    cmd = f"docker run {' '.join(flags)} {image} {command}".strip()
    r = _sh(cmd, timeout=60)
    r["command"] = cmd
    return _ok(r)


@mcp.tool()
def docker_stats(container: str = "") -> str:
    """
    Show CPU and memory usage of Docker containers (snapshot, not live).

    Args:
        container: Container name/ID to inspect. Leave empty for all containers.

    Returns:
        JSON with CPU%, memory usage, and network I/O per container.
    """
    target = container or "--all"
    r = _sh(
        f'docker stats --no-stream {target} --format '
        '"{{{{.Name}}}}\\t{{{{.CPUPerc}}}}\\t{{{{.MemUsage}}}}\\t{{{{.NetIO}}}}\\t{{{{.BlockIO}}}}"',
        timeout=15,
    )
    if not r["success"]:
        return _ok({"error": r["stderr"]})
    rows = []
    for line in r["stdout"].strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 4:
            rows.append({
                "name": parts[0], "cpu": parts[1],
                "memory": parts[2], "net_io": parts[3],
                "block_io": parts[4] if len(parts) > 4 else "",
            })
    return _ok({"containers": rows})


@mcp.tool()
def docker_system(action: str = "info") -> str:
    """
    Docker system management operations.

    Args:
        action: What to do:
                  "info"       — Docker version and system info
                  "df"         — disk usage by images/containers/volumes
                  "prune"      — remove stopped containers, dangling images, unused networks
                  "prune_all"  — aggressive cleanup (removes ALL unused images too)
                  "networks"   — list Docker networks
                  "volumes"    — list Docker volumes

    Returns:
        JSON with output.
    """
    cmds = {
        "info":      "docker info",
        "df":        "docker system df",
        "prune":     "docker system prune -f",
        "prune_all": "docker system prune -af --volumes",
        "networks":  "docker network ls",
        "volumes":   "docker volume ls",
    }
    cmd = cmds.get(action)
    if not cmd:
        return _ok({"error": f"Unknown action: {action}", "valid": list(cmds.keys())})
    r = _sh(cmd, timeout=60)
    return _ok({"action": action, "output": r["stdout"], "success": r["returncode"] == 0})


# ══════════════════════════════════════════════════════════════════
# 12. NETWORK
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def http_request(
    url: str,
    method: str = "GET",
    headers: str = "",
    body: str = "",
    follow_redirects: bool = True,
    timeout_seconds: int = 30,
) -> str:
    """
    Make an HTTP request (GET, POST, PUT, DELETE, PATCH).

    Args:
        url:               Full URL. Example: "https://api.github.com/repos/octocat/hello-world"
        method:            HTTP verb: GET, POST, PUT, DELETE, PATCH. Default: GET.
        headers:           Extra headers, comma-separated key:value pairs.
                           Example: "Authorization:Bearer token123,Content-Type:application/json"
        body:              Request body (for POST/PUT). Example: '{"name":"Alice"}'
        follow_redirects:  Follow HTTP redirects. Default: True.
        timeout_seconds:   Request timeout. Default: 30.

    Returns:
        JSON with status_code, headers (selected), body (parsed JSON or raw text).
    """
    flags = ["-s", "-i", f"--max-time {timeout_seconds}"]
    if follow_redirects:
        flags.append("-L")
    flags.extend(["-X", method.upper()])
    for h in [x.strip() for x in headers.split(",") if ":" in x]:
        flags.extend(["-H", h.strip()])
    if body:
        flags.extend(["-d", body])
        if "Content-Type" not in headers:
            flags.extend(["-H", "Content-Type: application/json"])
    cmd = f"curl {' '.join(repr(f) for f in flags)} {json.dumps(url)}"
    r = _sh(cmd, timeout=timeout_seconds + 5)
    raw = r["stdout"]
    # Split headers from body
    parts = raw.split("\r\n\r\n", 1)
    resp_headers = parts[0] if parts else ""
    resp_body = parts[1] if len(parts) > 1 else raw
    status_line = resp_headers.splitlines()[0] if resp_headers else ""
    try:
        parsed_body = json.loads(resp_body)
    except Exception:
        parsed_body = resp_body
    return _ok({
        "status_line": status_line,
        "body": parsed_body,
        "success": r["returncode"] == 0,
    })


@mcp.tool()
def ping(host: str, count: int = 4) -> str:
    """
    Ping a host to check connectivity and measure latency.

    Args:
        host:  Hostname or IP. Example: "google.com", "192.168.1.1", "localhost"
        count: Number of ping packets. Default: 4.

    Returns:
        JSON with ping output and average round-trip time.
    """
    r = _sh(f"ping -c {count} {host}", timeout=count * 3 + 5)
    lines = r["stdout"].splitlines()
    avg_line = next((l for l in lines if "avg" in l or "round-trip" in l), "")
    return _ok({
        "host": host,
        "reachable": r["returncode"] == 0,
        "output": r["stdout"],
        "avg_rtt": avg_line,
    })


@mcp.tool()
def dns_lookup(hostname: str, record_type: str = "A") -> str:
    """
    DNS lookup for a hostname.

    Args:
        hostname:    Domain name. Example: "github.com", "mail.google.com"
        record_type: DNS record type: A, AAAA, MX, TXT, CNAME, NS. Default: A.

    Returns:
        JSON with resolved IP/records.
    """
    r = _sh(f"dig +short {record_type} {hostname} 2>/dev/null || nslookup {hostname}")
    return _ok({"hostname": hostname, "record_type": record_type, "result": r["stdout"].strip()})


@mcp.tool()
def port_check(host: str, port: int, timeout_seconds: int = 5) -> str:
    """
    Check if a TCP port is open/reachable on a host.

    Args:
        host:            Hostname or IP. Example: "localhost", "192.168.1.100"
        port:            Port number. Example: 80, 443, 3000, 5432, 8080
        timeout_seconds: Connection timeout. Default: 5.

    Returns:
        JSON with open (true/false) and response time.
    """
    r = _sh(
        f"nc -z -w {timeout_seconds} {host} {port} && echo OPEN || echo CLOSED",
        timeout=timeout_seconds + 2,
    )
    open_status = "OPEN" in r["stdout"]
    return _ok({"host": host, "port": port, "open": open_status})


@mcp.tool()
def network_interfaces() -> str:
    """
    List all network interfaces with IP addresses, MAC addresses, and status.

    Returns:
        JSON with interface names, IPs, and link status.
    """
    r = _sh("ifconfig")
    r2 = _sh("networksetup -listallhardwareports 2>/dev/null | head -40")
    r3 = _sh("route -n get default 2>/dev/null | grep -E 'interface|gateway'")
    return _ok({
        "ifconfig": r["stdout"],
        "hardware_ports": r2["stdout"],
        "default_route": r3["stdout"].strip(),
    })


@mcp.tool()
def wifi_info() -> str:
    """
    Get current WiFi network details: SSID, signal strength, channel, security.

    Returns:
        JSON with WiFi connection details.
    """
    airport = "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport"
    r = _sh(f"{airport} -I 2>/dev/null || networksetup -getairportnetwork en0")
    r2 = _sh("networksetup -getairportpower en0 2>/dev/null")
    return _ok({"wifi": r["stdout"].strip(), "power": r2["stdout"].strip()})


@mcp.tool()
def traceroute(host: str, max_hops: int = 15) -> str:
    """
    Trace the network path to a host (shows each router hop).

    Args:
        host:     Target hostname or IP. Example: "github.com"
        max_hops: Maximum hops to trace. Default: 15.

    Returns:
        JSON with traceroute output.
    """
    r = _sh(f"traceroute -m {max_hops} {host}", timeout=max_hops * 5 + 10)
    return _ok({"host": host, "trace": r["stdout"]})


@mcp.tool()
def ssh_run(host: str, command: str, user: str = "", port: int = 22, key: str = "") -> str:
    """
    Run a shell command on a remote server via SSH.

    Args:
        host:    Remote hostname or IP. Example: "myserver.com", "192.168.1.50"
        command: Command to run remotely. Example: "ls /var/log", "df -h", "systemctl status nginx"
        user:    SSH username. Example: "ubuntu", "root". Leave empty to use current user.
        port:    SSH port. Default: 22.
        key:     Path to SSH private key. Example: "~/.ssh/id_rsa". Leave empty for default.

    Returns:
        JSON with remote stdout, stderr, returncode.
    """
    user_str = f"{user}@" if user else ""
    key_str = f"-i {_expand(key)}" if key else ""
    cmd = (
        f"ssh -o StrictHostKeyChecking=no -p {port} {key_str} "
        f"{user_str}{host} {json.dumps(command)}"
    )
    r = _sh(cmd, timeout=30)
    return _ok(r)


# ══════════════════════════════════════════════════════════════════
# 13. HOMEBREW
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def brew(command: str, timeout_seconds: int = 300) -> str:
    """
    Run any Homebrew command to manage macOS packages and applications.

    Homebrew must be installed. If not: /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

    Args:
        command:         Full brew command after "brew". Examples:
                           "install wget"         — install a CLI tool
                           "install --cask zoom"  — install a GUI app
                           "uninstall wget"       — remove a package
                           "list"                 — list all installed packages
                           "list --cask"          — list installed GUI apps
                           "search python"        — search for packages
                           "info node"            — show package info
                           "upgrade"              — upgrade all packages
                           "upgrade node"         — upgrade specific package
                           "update"               — update Homebrew itself
                           "services list"        — list running services
                           "services start postgresql" — start a service
                           "services stop postgresql"  — stop a service
                           "services restart nginx"    — restart a service
                           "tap homebrew/cask-fonts"   — add a tap
                           "doctor"               — diagnose Homebrew issues
                           "cleanup"              — remove old versions
        timeout_seconds: Timeout. Default: 300 (installs can be slow).

    Returns:
        JSON with stdout, stderr, success.
    """
    # Homebrew on Apple Silicon is at /opt/homebrew/bin/brew
    brew_paths = ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"]
    brew_bin = next((p for p in brew_paths if os.path.exists(p)), "brew")
    r = _sh(f"{brew_bin} {command}", timeout=timeout_seconds)
    r["command"] = f"brew {command}"
    return _ok(r)


# ══════════════════════════════════════════════════════════════════
# 14. SYSTEM EXTENDED
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def spotlight_search(query: str, kind: str = "", max_results: int = 20) -> str:
    """
    Search the Mac using Spotlight (fast system-wide file/content search).

    Args:
        query:       What to search for. Can be a filename, content, or metadata.
                     Examples: "project.py", "invoice 2024", "recipe chocolate"
        kind:        Optional file type filter. Examples:
                       "app"    — applications only
                       "pdf"    — PDF files
                       "image"  — images
                       "movie"  — video files
                       "music"  — audio files
                       "folder" — directories
                       "email"  — emails
        max_results: Maximum results. Default: 20.

    Returns:
        JSON with list of matching file paths.
    """
    kind_flag = f'-onlyin ~' if not kind else ""
    kind_clause = f'kMDItemKind == "*{kind}*"c &&' if kind else ""
    cmd = (
        f'mdfind -onlyin ~ {kind_clause and f"-interpret"} '
        f'{json.dumps(query)} 2>/dev/null | head -{max_results}'
    )
    # Simpler, reliable version:
    cmd = f'mdfind -onlyin ~ {json.dumps(query)} 2>/dev/null | head -{max_results}'
    if kind:
        cmd = (
            f'mdfind -onlyin ~ '
            f'"kMDItemContentTypeTree == \'*{kind}*\'c && '
            f'kMDItemDisplayName == \'*{query}*\'c" 2>/dev/null | head -{max_results}'
        )
    r = _sh(cmd)
    paths = [p for p in r["stdout"].splitlines() if p.strip()]
    return _ok({"query": query, "kind": kind, "count": len(paths), "results": paths})


@mcp.tool()
def defaults(action: str, domain: str, key: str = "", value: str = "", value_type: str = "string") -> str:
    """
    Read or write macOS application preferences (the 'defaults' system).

    Args:
        action:     "read"   — get a preference value
                    "write"  — set a preference value
                    "delete" — remove a preference key
                    "list"   — list all keys in a domain
        domain:     App bundle ID or "NSGlobalDomain" (system-wide).
                    Examples:
                      "com.apple.dock"
                      "com.apple.finder"
                      "com.apple.screensaver"
                      "NSGlobalDomain"
        key:        Preference key name. Example: "autohide", "AppleShowAllFiles"
        value:      New value for write action. Example: "true", "1", "~/Desktop"
        value_type: For write: "string", "bool", "int", "float", "array". Default: string.

    Common examples:
        defaults("write", "com.apple.dock", "autohide", "true", "bool")
        defaults("read",  "com.apple.dock", "autohide")
        defaults("write", "com.apple.finder", "AppleShowAllFiles", "true", "bool")
        defaults("write", "NSGlobalDomain", "ApplePressAndHoldEnabled", "false", "bool")

    Returns:
        JSON with result or success.
    """
    type_flag = {"bool": "-bool", "int": "-int", "float": "-float",
                 "array": "-array", "string": "-string"}.get(value_type, "-string")
    if action == "read":
        cmd = f"defaults read {domain} {key}" if key else f"defaults read {domain}"
    elif action == "write":
        cmd = f"defaults write {domain} {key} {type_flag} {value}"
    elif action == "delete":
        cmd = f"defaults delete {domain} {key}" if key else f"defaults delete {domain}"
    elif action == "list":
        cmd = f"defaults domains" if not domain else f"defaults read {domain}"
    else:
        return _ok({"error": f"Unknown action: {action}. Use: read/write/delete/list"})
    r = _sh(cmd)
    # Many defaults changes need app restart; note that
    note = ""
    if action == "write":
        note = "Some changes require restarting the app or running: killall Dock / killall Finder"
    return _ok({"success": r["returncode"] == 0, "output": r["stdout"].strip(), "note": note, "stderr": r["stderr"]})


@mcp.tool()
def caffeinate(duration_seconds: int = 3600) -> str:
    """
    Prevent the Mac from sleeping for a set duration.

    Args:
        duration_seconds: How long to keep Mac awake, in seconds.
                          Default: 3600 (1 hour). Use 0 to stop all caffeinate processes.

    Returns:
        JSON confirming caffeinate started (runs in background).
    """
    if duration_seconds == 0:
        r = _sh("pkill caffeinate")
        return _ok({"success": True, "action": "stopped all caffeinate processes"})
    _sh(f"caffeinate -t {duration_seconds} &")
    return _ok({
        "success": True,
        "duration_seconds": duration_seconds,
        "message": f"Mac will stay awake for {duration_seconds}s ({duration_seconds//60} min)",
    })


@mcp.tool()
def disk_info(action: str = "list", volume: str = "") -> str:
    """
    Disk and volume management on the Mac.

    Args:
        action: What to do:
                  "list"     — list all disks and partitions
                  "info"     — detailed info about a volume
                  "usage"    — disk space usage (df -h)
                  "eject"    — safely eject a volume
                  "mount"    — mount a volume
                  "unmount"  — unmount a volume
                  "repair"   — run First Aid on a volume (diskutil repairVolume)
        volume: Volume identifier or mount path for info/eject/mount/unmount/repair.
                Examples: "/dev/disk2", "/Volumes/MyDrive", "disk2s1"

    Returns:
        JSON with disk information.
    """
    if action == "list":
        r = _sh("diskutil list")
    elif action == "usage":
        r = _sh("df -h")
    elif action == "info" and volume:
        r = _sh(f"diskutil info {volume}")
    elif action == "eject" and volume:
        r = _sh(f"diskutil eject {volume}")
    elif action == "mount" and volume:
        r = _sh(f"diskutil mount {volume}")
    elif action == "unmount" and volume:
        r = _sh(f"diskutil unmount {volume}")
    elif action == "repair" and volume:
        r = _sh(f"diskutil repairVolume {volume}", timeout=120)
    else:
        return _ok({"error": f"Action '{action}' requires a volume argument, or unknown action."})
    return _ok({"action": action, "output": r["stdout"], "success": r["returncode"] == 0})


@mcp.tool()
def run_shortcut(shortcut_name: str, input_text: str = "") -> str:
    """
    Run a macOS Shortcuts automation by name.

    Args:
        shortcut_name: Name of the shortcut as it appears in the Shortcuts app.
                       Example: "Convert Screenshot", "Resize Image", "Daily Summary"
        input_text:    Optional text input to pass to the shortcut.

    Returns:
        JSON with shortcut output.
    """
    if input_text:
        cmd = f"echo {json.dumps(input_text)} | shortcuts run {json.dumps(shortcut_name)}"
    else:
        cmd = f"shortcuts run {json.dumps(shortcut_name)}"
    r = _sh(cmd, timeout=60)
    return _ok({"shortcut": shortcut_name, "output": r["stdout"].strip(),
                "success": r["returncode"] == 0, "stderr": r["stderr"]})


@mcp.tool()
def system_log(source: str = "system", lines: int = 50, filter_text: str = "") -> str:
    """
    Read macOS system or application logs.

    Args:
        source:      What logs to read:
                       "system"         — system-wide log (syslog)
                       "crash"          — crash reports
                       "install"        — software install log
                       "wifi"           — WiFi/networking log
                       or an app name like "Safari", "Xcode", "Terminal"
        lines:       Number of recent lines to return. Default: 50.
        filter_text: Optional text to grep for. Example: "error", "failed", "warning"

    Returns:
        JSON with log lines.
    """
    if source == "system":
        cmd = f"log show --last 1h --style compact 2>/dev/null | tail -{lines}"
    elif source == "crash":
        cmd = f"ls -lt ~/Library/Logs/DiagnosticReports/ | head -{lines}"
    elif source == "install":
        cmd = f"tail -{lines} /var/log/install.log"
    elif source == "wifi":
        cmd = f"log show --last 1h --predicate 'subsystem == \"com.apple.wifi\"' --style compact 2>/dev/null | tail -{lines}"
    else:
        cmd = f"log show --last 1h --predicate 'process == \"{source}\"' --style compact 2>/dev/null | tail -{lines}"
    if filter_text:
        cmd += f" | grep -i {json.dumps(filter_text)}"
    r = _sh(cmd, timeout=30)
    return _ok({"source": source, "lines": r["stdout"].splitlines(), "count": len(r["stdout"].splitlines())})


@mcp.tool()
def launchctl(action: str, service: str = "", plist_path: str = "") -> str:
    """
    Manage macOS launch services (background daemons and agents) via launchctl.

    Args:
        action:     What to do:
                      "list"      — list all loaded services
                      "start"     — start a service
                      "stop"      — stop a service
                      "load"      — load a plist file as a service
                      "unload"    — unload/remove a service
                      "status"    — check a service status
        service:    Service label. Example: "com.example.myapp", "com.apple.AirPlayXPCHelper"
                    Use with: start, stop, status
        plist_path: Path to .plist file. Use with: load, unload
                    Example: "~/Library/LaunchAgents/com.myapp.plist"

    Returns:
        JSON with output.
    """
    if action == "list":
        filter_svc = f"| grep {json.dumps(service)}" if service else ""
        r = _sh(f"launchctl list {filter_svc}")
    elif action in ("start", "stop") and service:
        r = _sh(f"launchctl {action} {service}")
    elif action == "status" and service:
        r = _sh(f"launchctl list {service}")
    elif action in ("load", "unload") and plist_path:
        r = _sh(f"launchctl {action} {_expand(plist_path)}")
    else:
        return _ok({"error": f"Action '{action}' needs service or plist_path argument."})
    return _ok({"action": action, "output": r["stdout"].strip(), "success": r["returncode"] == 0})


@mcp.tool()
def cron_job(action: str, schedule: str = "", command: str = "", identifier: str = "") -> str:
    """
    Manage cron jobs (scheduled tasks that run automatically).

    Args:
        action:     What to do:
                      "list"   — show all current cron jobs
                      "add"    — add a new cron job
                      "remove" — remove a cron job matching identifier/command text
        schedule:   Cron schedule for "add". Examples:
                      "0 9 * * *"       — every day at 9am
                      "*/15 * * * *"    — every 15 minutes
                      "0 0 * * 1"       — every Monday midnight
                      "@reboot"         — on system startup
        command:    Shell command to run. Example: "python3 ~/scripts/backup.py >> ~/logs/backup.log"
        identifier: Text to match when removing. Leave empty to remove by command text.

    Returns:
        JSON with success and current crontab.
    """
    if action == "list":
        r = _sh("crontab -l 2>/dev/null || echo '(no cron jobs)'")
        return _ok({"crontab": r["stdout"]})
    elif action == "add":
        if not schedule or not command:
            return _ok({"error": "Provide both schedule and command for adding a cron job."})
        new_entry = f"{schedule} {command}"
        existing = _sh("crontab -l 2>/dev/null").get("stdout", "")
        new_crontab = existing.rstrip("\n") + f"\n{new_entry}\n"
        r = subprocess.run("crontab -", input=new_crontab, shell=True,
                           capture_output=True, text=True)
        return _ok({"success": r.returncode == 0, "added": new_entry})
    elif action == "remove":
        match = identifier or command
        if not match:
            return _ok({"error": "Provide identifier or command text to match for removal."})
        existing = _sh("crontab -l 2>/dev/null").get("stdout", "")
        new_lines = [l for l in existing.splitlines() if match not in l]
        new_crontab = "\n".join(new_lines) + "\n"
        r = subprocess.run("crontab -", input=new_crontab, shell=True,
                           capture_output=True, text=True)
        return _ok({"success": r.returncode == 0, "removed_match": match})
    return _ok({"error": f"Unknown action: {action}. Use: list/add/remove"})


@mcp.tool()
def open_system_settings(panel: str = "") -> str:
    """
    Open macOS System Settings (or a specific panel).

    Args:
        panel: Optional settings panel to open directly. Examples:
                 "privacy"          — Privacy & Security
                 "accessibility"    — Accessibility
                 "displays"         — Displays
                 "battery"          — Battery
                 "wifi"             — Wi-Fi
                 "bluetooth"        — Bluetooth
                 "notifications"    — Notifications
                 "sound"            — Sound
                 "appearance"       — Appearance
                 "general"          — General
                 "keyboard"         — Keyboard
                 "trackpad"         — Trackpad
                 "mouse"            — Mouse
                 "users"            — Users & Groups
                 "extensions"       — Extensions
               Leave empty to open System Settings main window.

    Returns:
        JSON with success.
    """
    panel_urls = {
        "privacy":       "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension",
        "accessibility": "x-apple.systempreferences:com.apple.preference.universalaccess",
        "displays":      "x-apple.systempreferences:com.apple.Displays-Settings.extension",
        "battery":       "x-apple.systempreferences:com.apple.Battery-Settings.extension",
        "wifi":          "x-apple.systempreferences:com.apple.wifi-settings-extension",
        "bluetooth":     "x-apple.systempreferences:com.apple.BluetoothSettings",
        "notifications": "x-apple.systempreferences:com.apple.Notifications-Settings.extension",
        "sound":         "x-apple.systempreferences:com.apple.Sound-Settings.extension",
        "appearance":    "x-apple.systempreferences:com.apple.Appearance-Settings.extension",
        "general":       "x-apple.systempreferences:com.apple.SystemProfiler.AboutExtension",
        "keyboard":      "x-apple.systempreferences:com.apple.Keyboard-Settings.extension",
        "trackpad":      "x-apple.systempreferences:com.apple.Trackpad-Settings.extension",
        "mouse":         "x-apple.systempreferences:com.apple.Mouse-Settings.extension",
        "users":         "x-apple.systempreferences:com.apple.Users-Groups-Settings.extension",
        "extensions":    "x-apple.systempreferences:com.apple.Extensions-Settings.extension",
    }
    if panel and panel in panel_urls:
        r = _sh(f"open {json.dumps(panel_urls[panel])}")
    else:
        r = _sh("open -a 'System Settings'")
    return _ok({"success": r["success"], "panel": panel or "main"})


# ══════════════════════════════════════════════════════════════════
# 15. FILE EXTENDED
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def zip_create(output_path: str, sources: list, compression: int = 6) -> str:
    """
    Create a .zip archive from files or folders.

    Args:
        output_path: Path for the output .zip file. Example: "~/Desktop/archive.zip"
        sources:     List of file/folder paths to include.
                     Example: ["~/Documents/report.pdf", "~/code/project/"]
        compression: Compression level 1 (fast) to 9 (max). Default: 6.

    Returns:
        JSON with success and output path.
    """
    out = _expand(output_path)
    src_list = " ".join(json.dumps(_expand(s)) for s in sources)
    r = _sh(f"zip -r -{compression} {json.dumps(out)} {src_list}", timeout=120)
    return _ok({"success": r["success"], "archive": out, "stderr": r["stderr"]})


@mcp.tool()
def zip_extract(archive_path: str, destination: str = "", list_only: bool = False) -> str:
    """
    Extract a .zip archive (or list its contents).

    Args:
        archive_path: Path to .zip file. Example: "~/Downloads/project.zip"
        destination:  Where to extract. Default: same directory as archive.
        list_only:    True = just list contents without extracting. Default: False.

    Returns:
        JSON with success, extracted files list or file listing.
    """
    src = _expand(archive_path)
    if list_only:
        r = _sh(f"unzip -l {json.dumps(src)}")
        return _ok({"archive": src, "listing": r["stdout"]})
    dst = _expand(destination) if destination else str(Path(src).parent)
    r = _sh(f"unzip -o {json.dumps(src)} -d {json.dumps(dst)}", timeout=120)
    return _ok({"success": r["success"], "destination": dst, "output": r["stdout"][-2000:]})


@mcp.tool()
def tar(action: str, archive_path: str, sources: list = None, destination: str = "") -> str:
    """
    Create or extract .tar / .tar.gz / .tar.bz2 archives.

    Args:
        action:       "create"  — create a new archive
                      "extract" — extract an archive
                      "list"    — list archive contents
        archive_path: Path to archive file. Example: "~/backup.tar.gz", "~/data.tar"
                      Extension determines compression: .gz, .bz2, .xz = compressed.
        sources:      Files/folders to include (for "create"). Example: ["~/Documents", "~/code"]
        destination:  Extract to this directory (for "extract"). Default: current directory.

    Returns:
        JSON with success and output.
    """
    arch = _expand(archive_path)
    compress_flag = ""
    if arch.endswith(".gz") or arch.endswith(".tgz"):
        compress_flag = "z"
    elif arch.endswith(".bz2"):
        compress_flag = "j"
    elif arch.endswith(".xz"):
        compress_flag = "J"

    if action == "create":
        srcs = " ".join(json.dumps(_expand(s)) for s in (sources or []))
        cmd = f"tar -c{compress_flag}f {json.dumps(arch)} {srcs}"
    elif action == "extract":
        dst_flag = f"-C {json.dumps(_expand(destination))}" if destination else ""
        cmd = f"tar -x{compress_flag}f {json.dumps(arch)} {dst_flag}"
    elif action == "list":
        cmd = f"tar -t{compress_flag}f {json.dumps(arch)}"
    else:
        return _ok({"error": f"Unknown action: {action}. Use: create/extract/list"})
    r = _sh(cmd, timeout=120)
    return _ok({"action": action, "archive": arch, "output": r["stdout"][:3000], "success": r["success"]})


@mcp.tool()
def file_checksum(file_path: str, algorithm: str = "sha256") -> str:
    """
    Compute a cryptographic hash/checksum of a file.

    Args:
        file_path:  Path to file. Example: "~/Downloads/installer.dmg"
        algorithm:  Hash algorithm: "md5", "sha1", "sha256", "sha512". Default: sha256.

    Returns:
        JSON with hash value and algorithm.
    """
    fp = _expand(file_path)
    cmds = {
        "md5":    f"md5 -q {json.dumps(fp)}",
        "sha1":   f"shasum -a 1 {json.dumps(fp)}",
        "sha256": f"shasum -a 256 {json.dumps(fp)}",
        "sha512": f"shasum -a 512 {json.dumps(fp)}",
    }
    cmd = cmds.get(algorithm)
    if not cmd:
        return _ok({"error": f"Unknown algorithm: {algorithm}. Use: md5/sha1/sha256/sha512"})
    r = _sh(cmd)
    hash_val = r["stdout"].split()[0] if r["stdout"] else ""
    return _ok({"file": fp, "algorithm": algorithm, "hash": hash_val, "success": r["success"]})


@mcp.tool()
def file_permissions(path: str, mode: str = "", owner: str = "") -> str:
    """
    Get or change file permissions and ownership.

    Args:
        path:  File or directory path. Example: "~/scripts/deploy.sh"
        mode:  New permission mode (chmod). Examples:
                 "755"   — rwxr-xr-x  (executable script)
                 "644"   — rw-r--r--  (regular file)
                 "600"   — rw-------  (private file like SSH key)
                 "+x"    — add execute permission
               Leave empty to just read current permissions.
        owner: New owner (chown). Example: "username", "username:groupname"
               Leave empty to skip ownership change.

    Returns:
        JSON with current permissions and any changes made.
    """
    p = _expand(path)
    info_r = _sh(f"ls -la {json.dumps(p)}")
    stat_r = _sh(f"stat -f '%Sp %Su %Sg' {json.dumps(p)}")
    result = {"path": p, "info": info_r["stdout"].strip(), "permissions": stat_r["stdout"].strip()}
    if mode:
        r = _sh(f"chmod {mode} {json.dumps(p)}")
        result["chmod"] = {"success": r["success"], "mode": mode}
    if owner:
        r = _sh(f"chown {owner} {json.dumps(p)}")
        result["chown"] = {"success": r["success"], "owner": owner}
    return _ok(result)


@mcp.tool()
def symlink(link_path: str, target_path: str, force: bool = False) -> str:
    """
    Create a symbolic link.

    Args:
        link_path:   Where to create the symlink. Example: "~/bin/myapp"
        target_path: What it should point to.  Example: "~/projects/myapp/bin/myapp"
        force:       Replace existing file/link at link_path. Default: False.

    Returns:
        JSON with success.
    """
    link = _expand(link_path)
    target = _expand(target_path)
    flag = "-sf" if force else "-s"
    r = _sh(f"ln {flag} {json.dumps(target)} {json.dumps(link)}")
    return _ok({"success": r["success"], "link": link, "target": target, "stderr": r["stderr"]})


@mcp.tool()
def file_metadata(path: str) -> str:
    """
    Get rich file metadata: type, dates, Spotlight attributes, EXIF for images.

    Args:
        path: File path. Example: "~/Photos/vacation.jpg", "~/Documents/contract.pdf"

    Returns:
        JSON with metadata including kind, dates, dimensions (for images), author, etc.
    """
    p = _expand(path)
    r = _sh(f"mdls {json.dumps(p)} 2>/dev/null")
    r2 = _sh(f"file {json.dumps(p)}")
    r3 = _sh(f"xattr -l {json.dumps(p)} 2>/dev/null | head -20")
    return _ok({
        "path": p,
        "kind": r2["stdout"].strip(),
        "spotlight": r["stdout"][:3000],
        "extended_attrs": r3["stdout"].strip(),
    })


# ══════════════════════════════════════════════════════════════════
# 16. MEDIA & SPEECH
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def speak(text: str, voice: str = "", rate: int = 0) -> str:
    """
    Make the Mac speak text aloud (text-to-speech).

    Args:
        text:  Text to speak. Example: "Task complete! Build succeeded."
        voice: Voice name. Examples: "Samantha", "Alex", "Ava", "Karen"
               Run: say -v '?' in terminal to list all voices.
               Leave empty for system default.
        rate:  Speaking rate in words per minute. Default: 0 (system default ≈ 175).
               Example: 150 (slower), 220 (faster).

    Returns:
        JSON with success.
    """
    flags = []
    if voice:
        flags.extend(["-v", voice])
    if rate > 0:
        flags.extend(["-r", str(rate)])
    flags_str = " ".join(flags)
    r = _sh(f"say {flags_str} {json.dumps(text)}", timeout=60)
    return _ok({"success": r["success"], "text": text[:100]})


@mcp.tool()
def convert_image(
    input_path: str,
    output_path: str,
    width: int = 0,
    height: int = 0,
    format: str = "",
) -> str:
    """
    Convert, resize, or change format of an image. Uses sips (built into macOS, no install needed).

    Args:
        input_path:  Source image. Example: "~/Photos/photo.png"
        output_path: Destination.  Example: "~/Desktop/photo_small.jpg"
        width:       Resize to this width in pixels (0 = keep original). Example: 800
        height:      Resize to this height in pixels (0 = keep original). Example: 600
                     If only width or only height given, aspect ratio is preserved.
        format:      Output format: "jpeg", "png", "tiff", "gif", "bmp", "pdf".
                     Leave empty to keep the same format.

    Returns:
        JSON with success and output path.
    """
    inp = _expand(input_path)
    out = _expand(output_path)
    flags = []
    if format:
        flags.extend(["--setProperty", "format", format])
    if width > 0 and height > 0:
        flags.extend(["--cropToHeightWidth", str(height), str(width)])
    elif width > 0:
        flags.extend(["--resampleWidth", str(width)])
    elif height > 0:
        flags.extend(["--resampleHeight", str(height)])
    flags_str = " ".join(flags)
    r = _sh(f"sips {flags_str} {json.dumps(inp)} --out {json.dumps(out)}", timeout=30)
    return _ok({"success": r["success"], "input": inp, "output": out, "stderr": r["stderr"]})


@mcp.tool()
def play_sound(file_path: str, wait: bool = True) -> str:
    """
    Play an audio file.

    Args:
        file_path: Path to audio file. Supports mp3, wav, aiff, m4a, aac, etc.
                   Example: "~/Music/song.mp3", "/System/Library/Sounds/Glass.aiff"
        wait:      True = wait until playback finishes. False = play in background.

    Returns:
        JSON with success.
    """
    fp = _expand(file_path)
    if wait:
        r = _sh(f"afplay {json.dumps(fp)}", timeout=600)
    else:
        _sh(f"afplay {json.dumps(fp)} &")
        return _ok({"success": True, "file": fp, "mode": "background"})
    return _ok({"success": r["success"], "file": fp})


@mcp.tool()
def screenshot_window(app_name: str, save_to: str = "", window_index: int = 1) -> str:
    """
    Take a screenshot of a specific application's window.

    Args:
        app_name:     App whose window to capture. Example: "Safari", "Terminal", "Xcode"
        save_to:      Where to save. Example: "~/Desktop/safari.png"
                      Leave empty to return base64 only.
        window_index: Which window (1 = frontmost). Default: 1.

    Returns:
        JSON with base64 image and/or saved path.
    """
    out = _expand(save_to) if save_to else tempfile.mktemp(suffix=".png", dir="/tmp")
    # screencapture -l captures a window by CGWindowID — use AppleScript to get it first
    # Simpler: focus app then screencapture -w (interactive) isn't great for agents
    # Better: use screencapture with -o (no shadow) on the focused window
    _osa(f'tell application "{app_name}" to activate')
    import time; time.sleep(0.5)
    r = subprocess.run(["screencapture", "-x", "-o", "-l",
                        # Get window ID via AppleScript
                        out], capture_output=True)
    # Fallback: just take full screenshot
    subprocess.run(["screencapture", "-x", out], capture_output=True)
    try:
        with open(out, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        result = {"success": True, "app": app_name, "base64": b64,
                  "mime_type": "image/png", "path": out if save_to else ""}
        if not save_to:
            os.unlink(out)
        return _ok(result)
    except Exception as e:
        return _ok({"error": str(e)})


@mcp.tool()
def record_screen(action: str, output_path: str = "~/Desktop/recording.mp4", duration: int = 0) -> str:
    """
    Start or stop screen recording.

    Args:
        action:      "start" — begin recording
                     "stop"  — stop recording (sends SIGINT to screencapture)
        output_path: Where to save the recording. Default: ~/Desktop/recording.mp4
        duration:    Auto-stop after this many seconds (0 = record until stop is called).

    Returns:
        JSON with status.
    """
    out = _expand(output_path)
    if action == "start":
        if duration > 0:
            cmd = f"screencapture -v -V {duration} {json.dumps(out)}"
        else:
            cmd = f"screencapture -v {json.dumps(out)}"
        _sh(f"nohup {cmd} &")
        return _ok({"success": True, "action": "recording", "output": out,
                    "note": "Call record_screen('stop') to stop, or it auto-stops after duration."})
    elif action == "stop":
        r = _sh("pkill -SIGINT screencapture 2>/dev/null || pkill screencapture")
        return _ok({"success": True, "action": "stopped", "output": out})
    return _ok({"error": f"Unknown action: {action}. Use: start/stop"})


# ══════════════════════════════════════════════════════════════════
# 17. DEVELOPMENT EXTENDED
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def python_venv(action: str, venv_path: str, command: str = "", python_version: str = "") -> str:
    """
    Create and use Python virtual environments.

    Args:
        action:         What to do:
                          "create"  — create a new virtualenv
                          "run"     — run a command inside the venv
                          "install" — install packages into the venv (pip install)
                          "info"    — show venv Python version and installed packages
                          "delete"  — remove the virtualenv
        venv_path:      Path to the venv directory. Example: "~/projects/myapp/.venv"
        command:        For "run": shell command. Example: "python app.py"
                        For "install": packages. Example: "flask sqlalchemy gunicorn"
        python_version: For "create": Python version. Example: "3.13", "3.11".
                        Leave empty for system default.

    Returns:
        JSON with stdout, stderr, success.
    """
    vp = _expand(venv_path)
    if action == "create":
        if python_version:
            r = _sh(f"uv venv --python {python_version} {json.dumps(vp)}", timeout=120)
            if not r["success"]:
                r = _sh(f"python{python_version} -m venv {json.dumps(vp)}", timeout=60)
        else:
            r = _sh(f"python3 -m venv {json.dumps(vp)}", timeout=60)
        return _ok({"success": r["success"], "venv": vp, "stderr": r["stderr"]})
    elif action == "run":
        activate = f"source {json.dumps(os.path.join(vp, 'bin', 'activate'))}"
        r = _sh(f"{activate} && {command}", timeout=120)
        return _ok(r)
    elif action == "install":
        pip = os.path.join(vp, "bin", "pip")
        r = _sh(f"{json.dumps(pip)} install {command}", timeout=180)
        return _ok(r)
    elif action == "info":
        python_bin = os.path.join(vp, "bin", "python")
        r = _sh(f"{json.dumps(python_bin)} --version && {json.dumps(pip := os.path.join(vp,'bin','pip'))} list")
        return _ok({"venv": vp, "output": r["stdout"]})
    elif action == "delete":
        r = _sh(f"rm -rf {json.dumps(vp)}")
        return _ok({"success": r["success"], "deleted": vp})
    return _ok({"error": f"Unknown action: {action}. Use: create/run/install/info/delete"})


@mcp.tool()
def swift_run(code: str = "", file_path: str = "", args: str = "") -> str:
    """
    Run Swift code or a Swift script.

    Args:
        code:      Swift code to execute directly. Example:
                     import Foundation
                     print("Hello from Swift!")
                     print(Int.max)
        file_path: Path to a .swift file to run. Example: "~/scripts/process.swift"
                   Use either code or file_path, not both.
        args:      Arguments to pass to the Swift script.

    Returns:
        JSON with stdout, stderr, success.
    """
    if code:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".swift", delete=False) as f:
            f.write(code)
            tmp = f.name
        try:
            r = _sh(f"swift {tmp} {args}", timeout=60)
        finally:
            os.unlink(tmp)
    elif file_path:
        fp = _expand(file_path)
        r = _sh(f"swift {json.dumps(fp)} {args}", timeout=60)
    else:
        return _ok({"error": "Provide either code or file_path."})
    return _ok(r)


@mcp.tool()
def sqlite(db_path: str, query: str, params: list = None) -> str:
    """
    Run a SQL query on a SQLite database file.

    Args:
        db_path: Path to .sqlite or .db file. Example: "~/data/app.db", ":memory:"
        query:   SQL query. Examples:
                   "SELECT * FROM users LIMIT 10"
                   "INSERT INTO logs (event, ts) VALUES ('start', datetime('now'))"
                   ".tables"   (list all tables)
                   ".schema"   (show all table schemas)
        params:  Optional list of query parameters for ? placeholders.
                 Example: ["Alice", 30] for "WHERE name=? AND age=?"

    Returns:
        JSON with rows (for SELECT) or success (for INSERT/UPDATE/DELETE).
    """
    try:
        import sqlite3
        db = ":memory:" if db_path == ":memory:" else _expand(db_path)
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(query, params or [])
        if query.strip().upper().startswith("SELECT") or query.startswith("."):
            rows = [dict(r) for r in cursor.fetchall()]
            conn.close()
            return _ok({"rows": rows, "count": len(rows), "success": True})
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return _ok({"success": True, "rows_affected": affected})
    except Exception as e:
        # Fallback to sqlite3 CLI for dot-commands like .tables, .schema
        db_abs = ":memory:" if db_path == ":memory:" else _expand(db_path)
        r = _sh(f'echo {json.dumps(query)} | sqlite3 {json.dumps(db_abs)}')
        if r["success"]:
            return _ok({"output": r["stdout"], "success": True})
        return _ok({"error": str(e), "success": False})


@mcp.tool()
def make(project_path: str, target: str = "", variables: str = "") -> str:
    """
    Run make targets in a project with a Makefile.

    Args:
        project_path: Directory containing Makefile. Example: "~/projects/myapp"
        target:       Makefile target. Examples: "build", "test", "clean", "install", "all"
                      Leave empty to run the default target.
        variables:    Extra make variables. Example: "DEBUG=1 VERSION=2.0"

    Returns:
        JSON with stdout, stderr, success.
    """
    cwd = _expand(project_path)
    r = _sh(f"make {target} {variables}".strip(), cwd=cwd, timeout=300)
    r["command"] = f"make {target}".strip()
    return _ok(r)


@mcp.tool()
def xcode_build(
    project_path: str,
    scheme: str = "",
    action: str = "build",
    destination: str = "generic/platform=macOS",
    extra_args: str = "",
) -> str:
    """
    Build, test, or archive an Xcode project/workspace.

    Args:
        project_path: Directory of .xcodeproj or .xcworkspace. Example: "~/projects/MyApp"
        scheme:       Xcode scheme to build. Example: "MyApp", "MyAppTests"
                      Leave empty to list available schemes.
        action:       xcodebuild action:
                        "build"        — compile the project
                        "test"         — run unit tests
                        "clean"        — clean build artifacts
                        "archive"      — create archive for distribution
                        "list"         — list schemes and targets
        destination:  Build destination. Examples:
                        "generic/platform=macOS"
                        "platform=iOS Simulator,name=iPhone 15"
        extra_args:   Extra xcodebuild flags.

    Returns:
        JSON with build output (truncated to last 3000 chars) and success.
    """
    cwd = _expand(project_path)
    if action == "list":
        r = _sh("xcodebuild -list", cwd=cwd, timeout=30)
        return _ok({"output": r["stdout"], "success": r["success"]})
    scheme_flag = f"-scheme {json.dumps(scheme)}" if scheme else ""
    dest_flag = f"-destination {json.dumps(destination)}"
    cmd = f"xcodebuild {action} {scheme_flag} {dest_flag} {extra_args} | tail -100"
    r = _sh(cmd, cwd=cwd, timeout=600)
    return _ok({
        "action": action,
        "output": r["stdout"][-3000:],
        "stderr": r["stderr"][-1000:],
        "success": "BUILD SUCCEEDED" in r["stdout"] or r["returncode"] == 0,
    })


@mcp.tool()
def pod(project_path: str, command: str) -> str:
    """
    Run CocoaPods commands for iOS/macOS dependency management.

    Args:
        project_path: Directory with Podfile. Example: "~/projects/MyiOSApp"
        command:      Pod command. Examples:
                        "install"      — install pods from Podfile.lock
                        "update"       — update pods to latest versions
                        "update Alamofire" — update a specific pod
                        "init"         — create a new Podfile
                        "list"         — list available pods
                        "search Alamofire" — search for a pod

    Returns:
        JSON with stdout, stderr, success.
    """
    cwd = _expand(project_path)
    r = _sh(f"pod {command}", cwd=cwd, timeout=300)
    r["command"] = f"pod {command}"
    return _ok(r)


@mcp.tool()
def code_format(file_path: str, formatter: str = "auto") -> str:
    """
    Format source code using the appropriate formatter for the file type.

    Args:
        file_path: Source code file to format. Example: "~/code/app.py", "~/src/App.tsx"
        formatter: Which formatter to use:
                     "auto"        — detect from file extension (default)
                     "black"       — Python (pip install black)
                     "prettier"    — JS/TS/CSS/HTML/JSON (npm install -g prettier)
                     "swiftformat" — Swift (brew install swiftformat)
                     "gofmt"       — Go (built into Go toolchain)
                     "rustfmt"     — Rust (comes with rustup)
                     "clang-format"— C/C++/ObjC (brew install clang-format)

    Returns:
        JSON with success and any formatter output.
    """
    fp = _expand(file_path)
    ext = Path(fp).suffix.lower()
    if formatter == "auto":
        auto_map = {
            ".py": "black", ".js": "prettier", ".jsx": "prettier",
            ".ts": "prettier", ".tsx": "prettier", ".json": "prettier",
            ".css": "prettier", ".html": "prettier", ".md": "prettier",
            ".swift": "swiftformat", ".go": "gofmt",
            ".rs": "rustfmt", ".c": "clang-format", ".cpp": "clang-format",
            ".m": "clang-format",
        }
        formatter = auto_map.get(ext, "prettier")
    cmds = {
        "black":        f"black {json.dumps(fp)}",
        "prettier":     f"prettier --write {json.dumps(fp)}",
        "swiftformat":  f"swiftformat {json.dumps(fp)}",
        "gofmt":        f"gofmt -w {json.dumps(fp)}",
        "rustfmt":      f"rustfmt {json.dumps(fp)}",
        "clang-format": f"clang-format -i {json.dumps(fp)}",
    }
    cmd = cmds.get(formatter)
    if not cmd:
        return _ok({"error": f"Unknown formatter: {formatter}"})
    r = _sh(cmd, timeout=30)
    return _ok({"success": r["success"], "formatter": formatter, "file": fp, "output": r["stdout"] + r["stderr"]})


@mcp.tool()
def env_file(action: str, file_path: str, key: str = "", value: str = "") -> str:
    """
    Read or write .env files (environment variable files).

    Args:
        action:    "read"   — read all variables from the .env file
                   "get"    — get the value of a specific key
                   "set"    — set/update a key=value pair
                   "delete" — remove a key
                   "list"   — list all keys (without values, for privacy)
        file_path: Path to .env file. Example: "~/projects/myapp/.env"
        key:       Variable name. Example: "DATABASE_URL", "API_KEY"
        value:     New value for "set" action. Example: "postgres://localhost/mydb"

    Returns:
        JSON with the env variable data.
    """
    fp = Path(_expand(file_path))
    content = fp.read_text() if fp.exists() else ""
    lines = content.splitlines()

    def parse_env(text: str) -> dict:
        result = {}
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                result[k.strip()] = v.strip().strip('"').strip("'")
        return result

    if action == "read":
        return _ok({"file": str(fp), "variables": parse_env(content)})
    elif action == "get":
        vars_ = parse_env(content)
        return _ok({"key": key, "value": vars_.get(key), "found": key in vars_})
    elif action == "list":
        vars_ = parse_env(content)
        return _ok({"keys": list(vars_.keys()), "count": len(vars_)})
    elif action == "set":
        new_lines = []
        found = False
        for line in lines:
            if line.startswith(f"{key}=") or line.startswith(f"{key} ="):
                new_lines.append(f'{key}="{value}"')
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f'{key}="{value}"')
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("\n".join(new_lines) + "\n")
        return _ok({"success": True, "key": key, "action": "set"})
    elif action == "delete":
        new_lines = [l for l in lines if not l.startswith(f"{key}=") and not l.startswith(f"{key} =")]
        fp.write_text("\n".join(new_lines) + "\n")
        return _ok({"success": True, "key": key, "action": "deleted"})
    return _ok({"error": f"Unknown action: {action}. Use: read/get/set/delete/list"})


# ══════════════════════════════════════════════════════════════════
# 18. COMMUNICATION (iMessage, Mail, Notes, Reminders, Calendar)
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def send_imessage(recipient: str, message: str) -> str:
    """
    Send an iMessage or SMS via the Messages app.

    Args:
        recipient: Phone number or Apple ID email.
                   Examples: "+15551234567", "friend@icloud.com", "John Appleseed"
        message:   Text to send. Example: "The build is done! ✅"

    Returns:
        JSON with success.
    """
    safe_msg = message.replace('"', '\\"').replace("'", "\\'")
    safe_rec = recipient.replace('"', '\\"')
    script = f'''
tell application "Messages"
    set targetService to 1st service whose service type = iMessage
    set targetBuddy to buddy "{safe_rec}" of targetService
    send "{safe_msg}" to targetBuddy
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "recipient": recipient, "stderr": r["stderr"]})


@mcp.tool()
def send_email(to: str, subject: str, body: str, cc: str = "", attachments: list = None) -> str:
    """
    Send an email via the macOS Mail app.

    Args:
        to:          Recipient email address(es), comma-separated.
                     Example: "alice@example.com", "alice@example.com,bob@example.com"
        subject:     Email subject line. Example: "Build Report - April 28"
        body:        Email body text (plain text or HTML).
        cc:          CC recipients (optional), comma-separated.
        attachments: List of file paths to attach. Example: ["~/report.pdf", "~/data.csv"]

    Returns:
        JSON with success.
    """
    safe_sub = subject.replace('"', '\\"')
    safe_body = body.replace('"', '\\"').replace("\n", "\\n")
    to_list = [a.strip() for a in to.split(",")]
    to_script = "\n".join(
        f'make new to recipient at end of to recipients of newMsg with properties {{address:"{addr}"}}'
        for addr in to_list
    )
    cc_script = ""
    if cc:
        cc_list = [a.strip() for a in cc.split(",")]
        cc_script = "\n".join(
            f'make new cc recipient at end of cc recipients of newMsg with properties {{address:"{addr}"}}'
            for addr in cc_list
        )
    att_script = ""
    if attachments:
        att_script = "\n".join(
            f'make new attachment with properties {{file name:POSIX file "{_expand(a)}"}} at after last paragraph of content of newMsg'
            for a in attachments
        )
    script = f'''
tell application "Mail"
    set newMsg to make new outgoing message with properties {{subject:"{safe_sub}", content:"{safe_body}", visible:true}}
    tell newMsg
        {to_script}
        {cc_script}
        {att_script}
    end tell
    send newMsg
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "to": to, "subject": subject, "stderr": r["stderr"]})


@mcp.tool()
def create_note(title: str, body: str, folder: str = "") -> str:
    """
    Create a new note in the Notes app.

    Args:
        title:  Note title. Example: "Meeting Notes - April 28"
        body:   Note content. Can include newlines. Example: "- Item 1\n- Item 2"
        folder: Notes folder to put it in. Example: "Work", "Personal"
                Leave empty for default (Notes folder).

    Returns:
        JSON with success.
    """
    safe_title = title.replace('"', '\\"')
    safe_body = body.replace('"', '\\"').replace("\n", "\\n")
    if folder:
        safe_folder = folder.replace('"', '\\"')
        script = f'''
tell application "Notes"
    tell account "iCloud"
        tell folder "{safe_folder}"
            make new note with properties {{name:"{safe_title}", body:"{safe_title}\\n{safe_body}"}}
        end tell
    end tell
end tell
'''
    else:
        script = f'''
tell application "Notes"
    make new note with properties {{name:"{safe_title}", body:"{safe_title}\\n{safe_body}"}}
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "title": title, "stderr": r["stderr"]})


@mcp.tool()
def create_reminder(
    title: str,
    due_date: str = "",
    notes: str = "",
    list_name: str = "Reminders",
) -> str:
    """
    Create a reminder in the Reminders app.

    Args:
        title:     Reminder text. Example: "Review pull request #42"
        due_date:  When it's due. Example: "2024-12-25 09:00", "tomorrow at 3pm"
                   Leave empty for no due date.
        notes:     Additional notes. Example: "See JIRA ticket ABC-123"
        list_name: Reminders list. Default: "Reminders".

    Returns:
        JSON with success.
    """
    safe_title = title.replace('"', '\\"')
    safe_notes = notes.replace('"', '\\"')
    safe_list = list_name.replace('"', '\\"')
    due_script = ""
    if due_date:
        safe_date = due_date.replace('"', '\\"')
        due_script = f'set due date of newReminder to date "{safe_date}"'
    notes_script = f'set body of newReminder to "{safe_notes}"' if notes else ""
    script = f'''
tell application "Reminders"
    set targetList to list "{safe_list}"
    set newReminder to make new reminder at end of reminders of targetList with properties {{name:"{safe_title}"}}
    {due_script}
    {notes_script}
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "title": title, "list": list_name, "stderr": r["stderr"]})


@mcp.tool()
def create_calendar_event(
    title: str,
    start_time: str,
    end_time: str,
    calendar: str = "",
    notes: str = "",
    location: str = "",
    all_day: bool = False,
) -> str:
    """
    Create a calendar event in the Calendar app.

    Args:
        title:      Event name. Example: "Team standup"
        start_time: Start date/time. Example: "2024-12-25 10:00", "Monday 2pm"
        end_time:   End date/time.   Example: "2024-12-25 10:30"
        calendar:   Calendar name. Example: "Work", "Personal". Default: first available.
        notes:      Event notes/description.
        location:   Event location. Example: "Conference Room B", "https://zoom.us/..."
        all_day:    True = all-day event (ignore times). Default: False.

    Returns:
        JSON with success.
    """
    safe_title = title.replace('"', '\\"')
    safe_notes = notes.replace('"', '\\"')
    safe_loc = location.replace('"', '\\"')
    notes_prop = f', description:"{safe_notes}"' if notes else ""
    loc_prop = f', location:"{safe_loc}"' if location else ""
    if calendar:
        safe_cal = calendar.replace('"', '\\"')
        cal_script = f'set targetCal to calendar "{safe_cal}"'
    else:
        cal_script = "set targetCal to first calendar whose writable is true"
    script = f'''
tell application "Calendar"
    {cal_script}
    set startDate to date "{start_time}"
    set endDate to date "{end_time}"
    set newEvent to make new event at end of events of targetCal with properties {{summary:"{safe_title}", start date:startDate, end date:endDate{notes_prop}{loc_prop}}}
    reload calendars
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "title": title, "start": start_time, "stderr": r["stderr"]})


# ══════════════════════════════════════════════════════════════════
# 19. ADVANCED UI & ACCESSIBILITY
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def drag_mouse(from_x: int, from_y: int, to_x: int, to_y: int, duration_ms: int = 500) -> str:
    """
    Click and drag from one screen position to another.

    Use for: drag-and-drop, slider controls, selecting text ranges, resizing.

    Args:
        from_x:      Start X coordinate (where to click and hold).
        from_y:      Start Y coordinate.
        to_x:        End X coordinate (where to release).
        to_y:        End Y coordinate.
        duration_ms: Drag duration in milliseconds. Default: 500ms.

    Returns:
        JSON with success.
    """
    if CLICLICK:
        delay = duration_ms / 1000.0
        r = subprocess.run(
            [CLICLICK, "-w", str(duration_ms),
             f"dd:{from_x},{from_y}", f"dm:{to_x},{to_y}", f"du:{to_x},{to_y}"],
            capture_output=True,
        )
        if r.returncode == 0:
            return _ok({"success": True, "from": [from_x, from_y], "to": [to_x, to_y], "method": "cliclick"})
    script = f'''
tell application "System Events"
    set startPos to {{{from_x}, {from_y}}}
    set endPos to {{{to_x}, {to_y}}}
    -- Mouse down at start
    tell (item 1 of (every process)) to click at startPos
end tell
'''
    # Better: use cliclick with drag. If not available, use AppleScript mouse events
    r = _osa(
        f'tell application "System Events" to drag to {{{to_x},{to_y}}} from {{{from_x},{from_y}}}'
    )
    return _ok({"success": r["returncode"] == 0, "from": [from_x, from_y], "to": [to_x, to_y]})


@mcp.tool()
def click_menu_item(app_name: str, menu: str, menu_item: str, submenu_item: str = "") -> str:
    """
    Click a menu bar item in an application.

    Args:
        app_name:     App whose menu to click. Example: "Finder", "Safari", "Xcode"
        menu:         Top-level menu name. Example: "File", "Edit", "View", "Help"
        menu_item:    Menu item to click. Example: "New Window", "Find", "Preferences"
        submenu_item: If it's a submenu, the sub-item. Example: "By Date" under "Sort By"

    Returns:
        JSON with success.
    """
    safe_app = app_name.replace('"', '\\"')
    safe_menu = menu.replace('"', '\\"')
    safe_item = menu_item.replace('"', '\\"')
    if submenu_item:
        safe_sub = submenu_item.replace('"', '\\"')
        script = f'''
tell application "System Events"
    tell process "{safe_app}"
        click menu item "{safe_item}" of menu "{safe_menu}" of menu bar 1
        click menu item "{safe_sub}" of menu "{safe_item}" of menu "{safe_menu}" of menu bar 1
    end tell
end tell
'''
    else:
        script = f'''
tell application "System Events"
    tell process "{safe_app}"
        click menu item "{safe_item}" of menu "{safe_menu}" of menu bar 1
    end tell
end tell
'''
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "app": app_name, "menu": menu, "item": menu_item})


@mcp.tool()
def window_list() -> str:
    """
    List all open windows across all applications with their positions and sizes.

    Returns:
        JSON list of {app, window_title, bounds, minimized} for all visible windows.
    """
    script = '''
set result to {}
tell application "System Events"
    repeat with proc in (every process where background only is false)
        set appName to name of proc
        try
            repeat with win in (every window of proc)
                try
                    set winTitle to name of win
                    set winPos to position of win
                    set winSize to size of win
                    set isMin to value of attribute "AXMinimized" of win
                    set end of result to appName & "|" & winTitle & "|" & (item 1 of winPos) & "," & (item 2 of winPos) & "," & (item 1 of winSize) & "," & (item 2 of winSize) & "|" & isMin
                end try
            end repeat
        end try
    end repeat
end tell
return result
'''
    r = _osa(script)
    windows = []
    for line in r["stdout"].split(",\n") + r["stdout"].split(", "):
        parts = line.strip().split("|")
        if len(parts) >= 3:
            try:
                bounds = parts[2].split(",") if len(parts) > 2 else []
                windows.append({
                    "app": parts[0],
                    "title": parts[1] if len(parts) > 1 else "",
                    "bounds": bounds,
                    "minimized": parts[3].strip() if len(parts) > 3 else "false",
                })
            except Exception:
                pass
    if not windows:
        return _ok({"raw": r["stdout"][:2000], "note": "Parse as raw if structured list is empty"})
    return _ok({"count": len(windows), "windows": windows})


@mcp.tool()
def ui_elements(app_name: str, element_type: str = "button") -> str:
    """
    List UI elements (buttons, text fields, etc.) in an application's frontmost window.

    Useful for finding what to click when you don't know coordinates.

    Args:
        app_name:     App to inspect. Example: "Safari", "Xcode", "Terminal"
        element_type: Type of element to list:
                        "button"     — all clickable buttons
                        "textfield"  — text input fields
                        "checkbox"   — checkboxes
                        "link"       — hyperlinks
                        "menu"       — menu bar items
                        "toolbar"    — toolbar buttons
                        "all"        — everything (can be very long)

    Returns:
        JSON with list of element names/descriptions.
    """
    type_map = {
        "button":    "button", "textfield": "text field", "checkbox": "checkbox",
        "link":      "link",   "menu":      "menu",        "toolbar":  "toolbar button",
        "all":       "UI element",
    }
    elem = type_map.get(element_type, "button")
    script = f'''
tell application "System Events"
    tell process "{app_name}"
        set elemList to every {elem} of window 1
        set nameList to {{}}
        repeat with e in elemList
            try
                set end of nameList to (description of e) & " [" & (title of e) & "]"
            end try
        end repeat
        return nameList
    end tell
end tell
'''
    r = _osa(script)
    elements = [e.strip() for e in r["stdout"].split(",") if e.strip()]
    return _ok({
        "app": app_name,
        "element_type": element_type,
        "count": len(elements),
        "elements": elements,
    })


@mcp.tool()
def right_click_menu(x: int, y: int, menu_item: str = "") -> str:
    """
    Right-click at coordinates to show context menu, optionally clicking a menu item.

    Args:
        x:         X coordinate to right-click.
        y:         Y coordinate to right-click.
        menu_item: If provided, click this item in the context menu that appears.
                   Example: "Open With", "Copy", "Move to Trash", "New Folder"
                   Leave empty to just open the context menu.

    Returns:
        JSON with success.
    """
    if CLICLICK:
        r = subprocess.run([CLICLICK, f"rc:{x},{y}"], capture_output=True)
        if r.returncode == 0 and menu_item:
            import time
            time.sleep(0.3)
            safe_item = menu_item.replace('"', '\\"')
            script = f'''
tell application "System Events"
    click menu item "{safe_item}" of menu 1
end tell
'''
            r2 = _osa(script)
            return _ok({"success": r2["returncode"] == 0, "x": x, "y": y, "menu_item": menu_item})
        return _ok({"success": r.returncode == 0, "x": x, "y": y})
    script = f'tell application "System Events" to right click at {{{x}, {y}}}'
    r = _osa(script)
    return _ok({"success": r["returncode"] == 0, "x": x, "y": y})


# ══════════════════════════════════════════════════════════════════
# 20. SERVICES & DAEMONS
# ══════════════════════════════════════════════════════════════════

@mcp.tool()
def dock_manage(action: str, app_path: str = "", position: int = -1) -> str:
    """
    Manage the macOS Dock.

    Args:
        action:   What to do:
                    "list"    — list current Dock apps
                    "add"     — add an app to the Dock
                    "remove"  — remove an app from the Dock
                    "restart" — restart the Dock (apply changes)
                    "autohide_on"  — enable Dock auto-hide
                    "autohide_off" — disable Dock auto-hide
                    "size"    — get Dock tile size
        app_path: App path for add/remove. Example: "/Applications/Safari.app"
        position: Position to insert at for "add" (-1 = end). Default: -1.

    Returns:
        JSON with success and output.
    """
    if action == "list":
        r = _sh("defaults read com.apple.dock persistent-apps | grep _CFURLString | awk -F'\"' '{print $2}'")
        apps = [a for a in r["stdout"].splitlines() if a.strip()]
        return _ok({"dock_apps": apps, "count": len(apps)})
    elif action == "restart":
        r = _sh("killall Dock")
        return _ok({"success": r["success"], "note": "Dock restarted"})
    elif action == "autohide_on":
        _sh("defaults write com.apple.dock autohide -bool true && killall Dock")
        return _ok({"success": True, "action": "autohide enabled"})
    elif action == "autohide_off":
        _sh("defaults write com.apple.dock autohide -bool false && killall Dock")
        return _ok({"success": True, "action": "autohide disabled"})
    elif action == "size":
        r = _sh("defaults read com.apple.dock tilesize")
        return _ok({"dock_tile_size": r["stdout"].strip()})
    elif action == "add" and app_path:
        ap = _expand(app_path)
        # Use defaults to add to persistent-apps array
        script = f'''
tell application "Finder"
    set dockApp to POSIX file "{ap}"
    tell application "System Events"
        tell process "Dock"
            -- Use dockutil if available, else AppleScript
        end tell
    end tell
end tell
'''
        # Prefer dockutil if installed
        dockutil = shutil.which("dockutil")
        if dockutil:
            r = _sh(f"{dockutil} --add {json.dumps(ap)}")
        else:
            r = _sh(f"defaults write com.apple.dock persistent-apps -array-add '<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>{ap}</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>' && killall Dock")
        return _ok({"success": r["success"], "added": ap})
    elif action == "remove" and app_path:
        dockutil = shutil.which("dockutil")
        if dockutil:
            r = _sh(f"{dockutil} --remove {json.dumps(_expand(app_path))}")
        else:
            return _ok({"error": "Install dockutil for remove: brew install dockutil"})
        return _ok({"success": r["success"], "removed": app_path})
    return _ok({"error": f"Unknown action or missing arguments: {action}"})


@mcp.tool()
def login_items(action: str, app_path: str = "") -> str:
    """
    Manage Login Items (applications that launch at startup).

    Args:
        action:   What to do:
                    "list"   — list all current login items
                    "add"    — add an app to login items
                    "remove" — remove an app from login items
        app_path: Path to app for add/remove. Example: "/Applications/Dropbox.app"

    Returns:
        JSON with login items list or action result.
    """
    if action == "list":
        script = '''
tell application "System Events"
    set loginApps to {}
    repeat with loginItem in login items
        set end of loginApps to (name of loginItem) & ": " & (path of loginItem)
    end repeat
    return loginApps
end tell
'''
        r = _osa(script)
        items = [i.strip() for i in r["stdout"].split(",") if i.strip()]
        return _ok({"login_items": items, "count": len(items)})
    elif action == "add" and app_path:
        ap = _expand(app_path)
        script = f'tell application "System Events" to make new login item at end with properties {{path:"{ap}", hidden:false}}'
        r = _osa(script)
        return _ok({"success": r["returncode"] == 0, "added": ap})
    elif action == "remove" and app_path:
        app_name = Path(_expand(app_path)).stem
        script = f'tell application "System Events" to delete (login items whose name is "{app_name}")'
        r = _osa(script)
        return _ok({"success": r["returncode"] == 0, "removed": app_name})
    return _ok({"error": f"Unknown action or missing app_path: {action}"})


@mcp.tool()
def plist(action: str, file_path: str, key: str = "", value: str = "", value_type: str = "string") -> str:
    """
    Read or write macOS property list (.plist) files.

    Args:
        action:     "read"   — read entire plist as JSON
                    "get"    — get value of a specific key
                    "set"    — set/update a key
                    "delete" — remove a key
        file_path:  Path to .plist file.
                    Examples:
                      "~/Library/Preferences/com.apple.dock.plist"
                      "/Library/LaunchDaemons/com.example.service.plist"
        key:        Key to read/set/delete. Supports dot-notation for nested: "window.position.x"
        value:      New value for "set". Example: "true", "1280", "Hello"
        value_type: Type for "set": "string", "bool", "int", "float", "date". Default: string.

    Returns:
        JSON with plist content or value.
    """
    fp = _expand(file_path)
    type_flag = {"bool": "-bool", "int": "-integer", "float": "-float",
                 "string": "-string", "date": "-date"}.get(value_type, "-string")
    if action == "read":
        r = _sh(f"plutil -convert json -o - {json.dumps(fp)}")
        if r["success"]:
            try:
                return _ok({"file": fp, "content": json.loads(r["stdout"])})
            except Exception:
                pass
        r2 = _sh(f"defaults read {json.dumps(fp)}")
        return _ok({"file": fp, "content": r2["stdout"]})
    elif action == "get":
        r = _sh(f"defaults read {json.dumps(fp)} {json.dumps(key)}")
        return _ok({"key": key, "value": r["stdout"].strip(), "success": r["success"]})
    elif action == "set":
        r = _sh(f"defaults write {json.dumps(fp)} {json.dumps(key)} {type_flag} {json.dumps(value)}")
        return _ok({"success": r["success"], "key": key, "value": value})
    elif action == "delete":
        r = _sh(f"defaults delete {json.dumps(fp)} {json.dumps(key)}")
        return _ok({"success": r["success"], "deleted_key": key})
    return _ok({"error": f"Unknown action: {action}. Use: read/get/set/delete"})


@mcp.tool()
def keychain(action: str, service: str, account: str = "", password: str = "") -> str:
    """
    Access the macOS Keychain to get or store passwords/secrets.

    Args:
        action:   "get"    — retrieve a password for a service/account
                  "set"    — store a new password in the keychain
                  "delete" — remove a keychain entry
                  "list"   — list keychain entries matching service name
        service:  The service name (like a website or app name).
                  Example: "github.com", "MyApp API", "database-password"
        account:  Username/account identifier. Example: "alice@example.com", "admin"
        password: The password/secret to store (for "set" action).

    Returns:
        JSON with the password (for get) or success status.
    """
    if action == "get":
        acct_flag = f"-a {json.dumps(account)}" if account else ""
        r = _sh(f"security find-generic-password -s {json.dumps(service)} {acct_flag} -w 2>/dev/null || "
                f"security find-internet-password -s {json.dumps(service)} {acct_flag} -w 2>/dev/null")
        if r["success"] and r["stdout"].strip():
            return _ok({"success": True, "service": service, "password": r["stdout"].strip()})
        return _ok({"success": False, "service": service, "error": "Not found in keychain"})
    elif action == "set":
        acct = account or "default"
        r = _sh(
            f"security add-generic-password -s {json.dumps(service)} "
            f"-a {json.dumps(acct)} -w {json.dumps(password)} -U"
        )
        return _ok({"success": r["success"], "service": service, "account": acct})
    elif action == "delete":
        acct_flag = f"-a {json.dumps(account)}" if account else ""
        r = _sh(f"security delete-generic-password -s {json.dumps(service)} {acct_flag}")
        return _ok({"success": r["success"], "service": service})
    elif action == "list":
        r = _sh(f"security dump-keychain 2>/dev/null | grep {json.dumps(service)} | head -20")
        return _ok({"service": service, "output": r["stdout"]})
    return _ok({"error": f"Unknown action: {action}. Use: get/set/delete/list"})


# ══════════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("MacStudio Commander MCP server starting...", file=sys.stderr)
    mcp.run()
