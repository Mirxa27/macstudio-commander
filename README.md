# MacStudio Commander 🖥️

A comprehensive **MCP (Model Context Protocol) server** that gives AI agents complete control over macOS — terminal, files, apps, browser, mouse/keyboard, Docker, networking, and more.

Built for [LM Studio](https://lmstudio.ai) and compatible with any MCP client (Claude Desktop, etc.).

---

## What it does

**108 tools** across 20 categories let AI agents:

| Category | What agents can do |
|---|---|
| **Terminal** | Run any shell command, Python scripts, background processes |
| **Files** | Read, write, search, zip, move, copy, find files/folders |
| **Apps** | Launch, quit, focus, resize windows of any Mac app |
| **Browser** | Control Chrome & Safari — navigate, run JS, manage tabs |
| **Screen / UI** | Take screenshots, click, type, drag, press shortcuts |
| **Docker** | Manage containers, images, compose projects, build images |
| **Network** | HTTP requests, ping, DNS, port checks, SSH, WiFi info |
| **Homebrew** | Install/uninstall any brew package or cask app |
| **System** | Spotlight search, disk management, cron jobs, launchctl, system logs |
| **Dev Tools** | Git, npm, Python venvs, Xcode, SQLite, make, Swift, CocoaPods |
| **Media** | Text-to-speech, image conversion, audio playback, screen recording |
| **Communication** | Send iMessages, emails, create Notes/Reminders/Calendar events |
| **Clipboard** | Get and set clipboard content |
| **Keychain** | Securely read/write macOS Keychain passwords |
| **Quick Actions** | One-word shortcuts: `copy`, `paste`, `lock`, `dark_mode`, etc. |

---

## Requirements

- macOS 12 Ventura or later (Apple Silicon or Intel)
- [uv](https://docs.astral.sh/uv/) — fast Python package manager
- [LM Studio](https://lmstudio.ai) 0.3.5+ (or any MCP-compatible client)
- Python 3.11+ (installed automatically by uv)

**Optional but recommended:**
- [Homebrew](https://brew.sh) — for installing `cliclick` (better mouse/keyboard control)
- `cliclick` — precision mouse & keyboard tool (`brew install cliclick`)

---

## Quick Install (one command)

```bash
curl -fsSL https://raw.githubusercontent.com/mirxa2/macstudio-commander/main/install.sh | bash
```

> This installs uv (if needed), Python 3.13, all dependencies, and registers the server in LM Studio automatically.

---

## Manual Install

### 1. Install uv

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Restart your terminal (or run `source ~/.zprofile`).

### 2. Install Homebrew + cliclick (recommended)

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

After Homebrew installs, add it to your PATH (Apple Silicon):
```bash
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile && eval "$(/opt/homebrew/bin/brew shellenv)"
```

Then install cliclick:
```bash
brew install cliclick
```

### 3. Clone this repo

```bash
git clone https://github.com/mirxa2/macstudio-commander.git ~/macstudio-commander
cd ~/macstudio-commander
```

### 4. Test the server

```bash
uv run --python 3.13 --with mcp --with psutil server.py
```

You should see: `MacStudio Commander MCP server starting...`  
Press `Ctrl+C` to stop.

### 5. Register with LM Studio

Add this entry to `~/.lmstudio/mcp.json`:

```json
{
  "mcpServers": {
    "macstudio-commander": {
      "command": "/Users/YOUR_USERNAME/.local/bin/uv",
      "args": [
        "run",
        "--python", "3.13",
        "--with", "mcp",
        "--with", "psutil",
        "/Users/YOUR_USERNAME/macstudio-commander/server.py"
      ]
    }
  }
}
```

> Replace `YOUR_USERNAME` with your macOS username (run `whoami` to check).

Or run the install script which does this automatically:
```bash
bash install.sh
```

---

## LM Studio Setup

1. Open **LM Studio**
2. Go to **Developer** tab (top navigation)
3. Click **MCP Servers** in the left sidebar
4. You should see **macstudio-commander** listed and active
5. Load any model and start a new agent chat
6. The agent now has access to all 108 tools

> **Tip for small/local models:** Tell the agent to call `list_tools()` first — it returns all tools organized by category so the model knows what's available.

---

## macOS Permissions

Some tools require one-time permission grants in **System Settings → Privacy & Security**:

| Permission | Required for |
|---|---|
| **Accessibility** | Mouse clicks, keyboard input, window management |
| **Automation** | Controlling apps via AppleScript |
| **Screen Recording** | Taking screenshots |
| **Full Disk Access** | Reading files in protected locations |
| **Contacts** | Sending iMessages to contacts |

To grant: open **System Settings → Privacy & Security**, find each category, and add your **Terminal app** (or iTerm2).

---

## Usage Examples

Once connected, an AI agent can:

```
"Open Chrome and navigate to github.com"
→ Uses: launch_app("Google Chrome") + chrome("navigate", "https://github.com")

"Clone my repo, install dependencies, and run the dev server"
→ Uses: run_command("git clone ...") + npm("~/myapp", "install") + start_background_process("npm run dev")

"Take a screenshot and tell me what's on screen"
→ Uses: screenshot() → returns base64 image for vision model

"Create a Docker container running PostgreSQL on port 5432"
→ Uses: docker_run("postgres:16", "my_postgres", ports="5432:5432", env_vars="POSTGRES_PASSWORD=secret")

"Search for all Python files modified today"
→ Uses: run_command("find ~ -name '*.py' -newer ~/.zprofile")

"Send me an iMessage when the build finishes"
→ Uses: run_command("npm run build") + send_imessage("+1555...", "Build done! ✅")

"Install ffmpeg and convert my video to mp4"
→ Uses: brew("install ffmpeg") + run_command("ffmpeg -i input.mov output.mp4")
```

---

## All 108 Tools

<details>
<summary>Click to expand full tool list</summary>

### Terminal
`run_command` `run_python` `list_processes` `kill_process` `start_background_process`

### Files
`read_file` `write_file` `list_directory` `create_directory` `delete_path` `move_path` `copy_path` `find_files` `search_in_files`

### Applications
`launch_app` `quit_app` `list_running_apps` `focus_app` `get_active_app` `manage_window` `run_applescript`

### Browser
`open_url` `chrome` `safari`

### Screen & Mouse/Keyboard
`screenshot` `mouse_click` `mouse_move` `keyboard_type` `keyboard_shortcut` `scroll_at` `get_screen_info`

### Clipboard
`clipboard_get` `clipboard_set`

### System
`system_info` `send_notification` `open_file` `set_volume` `get_volume` `show_dialog` `get_input`

### Docker
`docker` `docker_containers` `docker_images` `docker_logs` `docker_exec` `docker_compose` `docker_build` `docker_run` `docker_stats` `docker_system`

### Network
`http_request` `ping` `dns_lookup` `port_check` `network_interfaces` `wifi_info` `traceroute` `ssh_run`

### Homebrew
`brew`

### System Extended
`spotlight_search` `defaults` `caffeinate` `disk_info` `run_shortcut` `system_log` `launchctl` `cron_job` `open_system_settings`

### File Extended
`zip_create` `zip_extract` `tar` `file_checksum` `file_permissions` `symlink` `file_metadata`

### Media & Speech
`speak` `convert_image` `play_sound` `screenshot_window` `record_screen`

### Development Extended
`python_venv` `swift_run` `sqlite` `make` `xcode_build` `pod` `code_format` `env_file`

### Communication
`send_imessage` `send_email` `create_note` `create_reminder` `create_calendar_event`

### Advanced UI
`drag_mouse` `click_menu_item` `window_list` `ui_elements` `right_click_menu`

### Services & Daemons
`dock_manage` `login_items` `plist` `keychain`

### Development
`git` `npm` `install_package`

### LM Studio
`lm_studio`

### Quick Actions
`quick_action` `list_tools`

</details>

---

## Troubleshooting

**Server not appearing in LM Studio**
- Restart LM Studio completely after editing `mcp.json`
- Check the path to `uv` is correct: `which uv`
- Check the path to `server.py` exists: `ls ~/macstudio-commander/server.py`

**Mouse/keyboard tools not working**
- Grant Accessibility permission: System Settings → Privacy & Security → Accessibility → add Terminal
- Install cliclick: `brew install cliclick`

**"command not found: brew"**
- Install Homebrew: `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`
- Then: `echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile && eval "$(/opt/homebrew/bin/brew shellenv)"`

**Python version errors**
- Run: `uv python install 3.13`

**AppleScript errors / app control not working**
- Grant Automation permission: System Settings → Privacy & Security → Automation → enable for Terminal

---

## License

MIT
