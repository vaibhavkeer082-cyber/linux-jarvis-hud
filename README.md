<div align="center">

# JarvisHUD

**A sleek, Spotlight-style AI command bar for Linux.**<br>
Type what you want in plain English — JarvisHUD opens apps and sites, plays YouTube videos, scaffolds projects, and runs shell commands in a new terminal.

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/UI-PyQt6-41CD52?logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Offline ready](https://img.shields.io/badge/offline-ready-5BE49B.svg)](#offline-mode)

<img src="docs/screenshot.png" alt="JarvisHUD running three actions: opening GitHub, playing a YouTube video, and creating a Python project" width="100%">

</div>

---

## Highlights

- **Frameless, centered, always-on-top HUD** — a dark translucent card with a cyan/indigo glow, animated thinking state, and a compact layout that expands only when there is something to show.
- **Natural language in, real actions out** — prompts become a validated JSON plan made of five action types: open app, open URL, play YouTube, create files/folders, and run a shell command.
- **Works with no API key** — a built-in offline parser understands common commands out of the box. Add a free Gemini or OpenRouter key for open-ended requests and richer file generation.
- **Automatic fallback chain** — Gemini → OpenRouter → offline parser. If a backend is missing, rate-limited, or returns unusable JSON, the HUD says so and keeps going.
- **YouTube that actually plays** — searches YouTube, reads the top result, and opens the watch URL directly in your browser. If the page can't be parsed, it falls back to the search results.
- **Projects, not just folders** — describe a Python, web, Node, or React project (or any nested structure) and JarvisHUD writes the files.
- **A real confirmation gate** — `sudo`, install/uninstall/upgrade, recursive deletes, disk writes, power commands, and remote-script pipes are held until you approve them. Catastrophic commands are blocked outright.
- **Shell commands in a new terminal** — commands run visibly in your terminal emulator, so `sudo` can prompt for a password and output stays readable.
- **Single instance** — launching JarvisHUD again focuses the existing HUD instead of opening duplicates.

## Demo commands

| What you type | What happens |
| --- | --- |
| `open firefox` | Launches Firefox (executable, friendly alias, `.desktop` entry, or Flatpak ID). |
| `open github.com` | Opens `https://github.com` in your default browser. |
| `open my browser` | Opens your default browser. |
| `play lofi hip hop on YouTube` | Resolves the top YouTube result and opens the watch page. |
| `search YouTube for Rust tutorials` | Finds the top result for “Rust tutorials” and plays it. |
| `google rust async tutorial` | Opens Google search results in your browser. |
| `create folder ~/projects/demo with folders src, docs and files README.md, src/main.py` | Creates the nested folder/file tree. |
| `create a python project called todo-app in ~/projects` | Scaffolds `main.py`, `README.md`, `requirements.txt`, and `.gitignore`. |
| `create a website called portfolio in ~/projects` | Scaffolds `index.html`, `style.css`, `script.js`, and `README.md`. |
| `install htop` | Asks for confirmation, then runs the right package-manager install command in a terminal. |
| `run echo hello` | Opens a terminal, runs the command, shows the exit code, and keeps the shell open. |
| `open firefox and play lofi on youtube` | Handles both actions in order. |

Everything in the table works with **no API key** through the offline parser. With an LLM key configured, you can also ask for arbitrary websites, scripts, documents, multi-step workflows, and system tasks.

<p align="center">
  <img src="docs/confirmation.png" alt="JarvisHUD confirmation panel for a sudo package install command" width="88%">
</p>

## Quick start

**Requirements:** Linux desktop (X11 or Wayland), Python 3.10+, and `python3-venv`. On Debian/Ubuntu:

```bash
sudo apt install python3 python3-venv python3-pip
```

Clone and install:

```bash
git clone https://github.com/vaibhavkeer082-cyber/linux-jarvis-hud.git
cd linux-jarvis-hud
./install_shortcut.sh
```

The installer:

- creates `.venv` in this checkout and installs `PyQt6` and `requests` (unless `--no-venv` is given),
- writes a launcher to `~/.local/bin/jarvis-hud`,
- adds a **JarvisHUD** entry to your application menu, plus an icon,
- creates a desktop shortcut if a Desktop folder exists (skip with `--no-desktop`),
- creates a starter config at `~/.config/jarvis-hud/.env` with permissions `600` (never overwrites an existing one),
- smoke-tests the launcher with `--version`.

Launch **JarvisHUD** from your app menu, the Desktop shortcut, or:

```bash
jarvis-hud
```

> The launcher points at this checkout, so `git pull` keeps it current. Re-run `./install_shortcut.sh` if you move the folder.

<details>
<summary><strong>Manual install (without the installer)</strong></summary>

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m jarvis_hud
```

Useful flags:

```bash
.venv/bin/python -m jarvis_hud --offline              # never call an LLM backend
.venv/bin/python -m jarvis_hud --no-single-instance   # allow multiple HUD processes
.venv/bin/python -m jarvis_hud --version
```

</details>

## Add an LLM key (optional)

JarvisHUD works immediately in offline mode. For open-ended natural-language planning, add a free key to `~/.config/jarvis-hud/.env`:

```dotenv
# Pick either or both — process environment variables override this file.
GEMINI_API_KEY=your_gemini_key_here
OPENROUTER_API_KEY=your_openrouter_key_here

# auto | gemini | openrouter | offline
JARVIS_BACKEND=auto
```

- **Gemini:** free key at <https://aistudio.google.com/apikey> — default model `gemini-3-flash-preview`.
- **OpenRouter:** free key at <https://openrouter.ai/keys> — default model `openrouter/free`.

Restart JarvisHUD after editing the file. The footer shows the active configuration, and every plan carries a badge (`GEMINI`, `OPENROUTER`, or `OFFLINE`).

### How backends are chosen

| `JARVIS_BACKEND` | Behavior |
| --- | --- |
| `auto` (default) | Try Gemini if its key is set, then OpenRouter if its key is set, then the offline parser. |
| `gemini` | Try Gemini only; fall back offline if its key is missing or the request fails. |
| `openrouter` | Try OpenRouter only; fall back offline if its key is missing or the request fails. |
| `offline` | Never make LLM calls. |

When a fallback happens, an amber notice explains why (for example, `Gemini model gemini-3-flash-preview unavailable (service temporarily unavailable: …) — used gemini-flash-lite-latest instead.`). API keys are redacted from error messages and excluded from `repr()`.

## Using JarvisHUD

| Key | Action |
| --- | --- |
| `Enter` | Plan and run the typed request. |
| `Esc` | Close the HUD. |
| `Ctrl+Enter` / `Alt+R` | Approve and run a pending confirmation. |
| `Alt+C` | Cancel a pending confirmation. |
| `Ctrl+L` | Refocus and select the input. |
| `Ctrl+Q` | Close the HUD. |

- While a plan is thinking or running, the input is locked and the message row animates.
- After a command finishes, the input re-enables so you can type another request without reopening the HUD.
- Planned actions are listed before execution. If any action needs confirmation, **all** actions wait until you press **Run**.
- Results appear in place: a green check or red cross on each row, with the real outcome underneath.

<p align="center">
  <img src="docs/idle.png" alt="JarvisHUD idle launch bar centered on the desktop" width="88%">
</p>

## Safety model

JarvisHUD treats LLM output as untrusted input and passes every action through validation and a risk gate before anything runs.

### Confirmation required

The amber confirmation panel appears for any command that:

- uses `sudo`, `doas`, or `pkexec`,
- installs, uninstalls, reinstalls, removes, or upgrades software (including `apt`, `pip`, `npm`, `pacman`, `dnf`, `snap`, `flatpak`, and similar),
- runs `rm` with both recursive and force flags (e.g. `rm -rf ~/old-project`),
- writes to disk devices (`dd`, `mkfs`, `wipefs`, `shred /dev/...`),
- restarts or powers off the machine,
- pipes a remote script into a shell (`curl ... | sh`, `wget ... | bash`).

**Cancel executes nothing.** Nothing is launched until you approve, and the executor itself refuses confirmation-required commands unless the UI passes `confirmed=True`.

### Blocked outright

These are rejected even if confirmed:

- fork bombs,
- deleting the filesystem root (`rm -rf /`, `rm -rf /*`, `--no-preserve-root` variants),
- formatting or repartitioning disks (`mkfs*`, `fdisk`, `parted`, `sfdisk`, `wipefs` on `/dev/...`),
- overwriting raw disk devices with `dd ... of=/dev/sd|nvme|...`,
- redirecting output directly onto a disk device (`> /dev/sda`).

### Execution boundaries

- Desktop apps, URLs, and terminals are spawned with argument lists — never `shell=True` — in a new session so closing the HUD doesn't kill what it opened.
- Shell commands are handed to a terminal emulator; JarvisHUD never asks for or stores your `sudo` password.
- URLs are restricted to `http://` and `https://` (`javascript:`, `file:`, `mailto:`, and other schemes are rejected).
- File actions only create entries **inside** the target path. Structure entries must be relative; `..`, absolute paths, null bytes, path conflicts, and oversized payloads are rejected.
- Limits: at most 6 actions per plan, 300 structure entries, depth 16, 1 MB per file, 4,000 characters per command.

> JarvisHUD reduces risk but is not a sandbox. Review commands in the confirmation panel, especially ones generated by an LLM.

## Action schema

The planner (LLM or offline) returns one JSON object, which is validated into `Action` objects before execution:

```json
{
  "message": "Opening GitHub, cueing up lofi, and scaffolding todo-app.",
  "actions": [
    { "action": "open_url", "url": "https://github.com" },
    { "action": "youtube_play", "query": "lofi hip hop" },
    {
      "action": "create_structure",
      "path": "~/projects/todo-app",
      "structure": {
        "main.py": "print('hello')\n",
        "README.md": "# todo-app\n",
        "src": { "utils.py": "" },
        "docs": {}
      }
    }
  ]
}
```

| Action | Required fields | Notes |
| --- | --- | --- |
| `open_app` | `app` | Executable name, friendly alias, `.desktop` name/stem, or Flatpak app ID. No shell flags. |
| `open_url` | `url` | `http`/`https` only; bare domains get `https://`, localhost/IPs get `http://`. |
| `youtube_play` | `query` | Search text. A YouTube URL is converted to `open_url`. |
| `create_structure` | `path`, `structure` | `structure` is a nested object: string/list = file contents, object = folder, empty object = empty folder. Slash keys such as `"src/main.py"` are expanded. |
| `run_command` | `command` (optional `description`) | Run through `bash -c` inside a new terminal window, followed by an interactive shell. |

## Configuration reference

Settings are read from `~/.config/jarvis-hud/.env`, then overridden by process environment variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `JARVIS_BACKEND` | `auto` | `auto`, `gemini`, `openrouter`, or `offline`. |
| `GEMINI_API_KEY` | — | Google Gemini API key. |
| `OPENROUTER_API_KEY` | — | OpenRouter API key. |
| `GEMINI_MODEL` | `gemini-3-flash-preview` | Preferred Gemini model. If it is removed, overloaded, or rate-limited, JarvisHUD automatically tries `gemini-flash-lite-latest`, `gemini-3.6-flash`, and `gemini-flash-latest` before falling back. |
| `OPENROUTER_MODEL` | `openrouter/free` | OpenRouter model slug. |
| `JARVIS_TIMEOUT` | `30` | LLM request timeout in seconds (clamped to 5–120). |
| `JARVIS_HUD_ENV_FILE` | `~/.config/jarvis-hud/.env` | Alternate config file path. |
| `JARVIS_HUD_TERMINAL` | auto-detect | Terminal command for shell actions; may include arguments (e.g. `kitty --single-instance`). |
| `TERMINAL` | auto-detect | Fallback terminal override if `JARVIS_HUD_TERMINAL` is unset. |

### Terminals

JarvisHUD looks for a terminal in this order: override, `x-terminal-emulator`, `gnome-terminal`, `kgx`, `konsole`, `xfce4-terminal`, `kitty`, `alacritty`, `wezterm`, `foot`, `tilix`, `mate-terminal`, `lxterminal`, `terminator`, `xterm`. It builds the correct argument style for each family (for example `gnome-terminal -- bash -c ...`, `kitty bash -c ...`, `xfce4-terminal -x bash -c ...`) and falls back to the next candidate if one exits immediately with an error.

### Desktop app resolution

For `open_app`, JarvisHUD tries, in order:

1. an executable with that exact name,
2. a friendly alias (e.g. `visual studio code` → `code`, `chrome` → `google-chrome`/`chromium`),
3. installed `.desktop` entries in XDG application folders (matching file stem or `Name`),
4. a Flatpak application ID such as `org.mozilla.firefox`.

## Offline mode

The offline parser is deterministic, needs no key, and makes no network calls while planning. It understands:

- **Open:** `open|launch|start|visit|go to|browse <app|site|url>`, web shortcuts like `youtube`, `gmail`, `github`, `maps`, and bare domains such as `github.com`.
- **Web search:** `google <query>`, `search for <query>`, `look up <query>`.
- **YouTube:** `play|watch <query> [on youtube]`, `search youtube for <query>`, `find <query> in yt`, `youtube: <query>`, direct YouTube URLs.
- **Files & projects:** `create folder ...`, `create file ... with content ...`, `mkdir -p ...`, project templates for `python`, `web`/`website`/`html`, `node`, and `react`; natural place names like `documents`, `desktop`, `downloads`, and `projects`.
- **Software:** `install <package> [using apt|dnf|pacman|...]`, `uninstall <package>`, with automatic package-manager detection.
- **Shell:** `run|execute <command>`, backtick-wrapped commands, `terminal: <command>`, direct commands (`sudo ...`, `git status`, `pip install ...`), and `open terminal and run ...`.
- **Compound requests:** `open firefox and play lofi on youtube`, `create folder X and create file Y`, and similar chains joined by `and`, `then`, or `;`.
- **Politeness:** greetings and wrappers such as “Hey Jarvis, can you … please?” are stripped.

Playing a YouTube query still needs internet access at execution time to resolve the top result. If resolution fails, JarvisHUD opens the YouTube search results page instead.

## How it works

```text
┌──────────────┐   prompt    ┌─────────────────────────────────────────┐
│  PyQt6 HUD   │────────────▶│ Planner                                 │
│  (main thread│             │  Gemini → OpenRouter → offline parser   │
│   stays snappy│            └──────────────────┬──────────────────────┘
└──────▲───────┘                                │ JSON plan
       │                                        ▼
       │                             ┌─────────────────────┐
       │                             │ Action validation   │  actions.py
       │                             └──────────┬──────────┘
       │                                        ▼
       │                             ┌─────────────────────┐
       │        confirmation?  ──yes─│ Risk assessment     │  actions.py
       │        (amber panel)        └──────────┬──────────┘
       │◀───────────────────────────────────────┤ no / approved
       │                                        ▼
       │                             ┌─────────────────────┐
       └──── per-action results ─────│ Executor            │  executor.py
                                     └─────────────────────┘
```

- **Planner** (`jarvis_hud/planner.py`) builds a strict system prompt, calls the selected backend, extracts JSON robustly, and validates every action. If the preferred Gemini model is unavailable, overloaded, rate-limited, or removed, the planner tries a short fallback model chain before giving up on Gemini. If an LLM returns no actions for something the offline parser understands, the offline actions are used as an enrichment.
- **UI** (`jarvis_hud/ui.py`) runs planning and execution on daemon worker threads and delivers results back through Qt signals. The window resizes around its content while staying centered.
- **YouTube resolver** (`jarvis_hud/youtube.py`) reads the first `videoRenderer` from YouTube's search page data, with a regex fallback, then opens the watch URL.
- **Single instance** (`jarvis_hud/app.py`) uses a per-user `QLocalServer`; a second launch asks the running HUD to present itself.

## Installation script reference

```text
./install_shortcut.sh [options]

  --no-venv       Use system Python instead of .venv (PyQt6 and requests must be installed)
  --no-desktop    Skip the Desktop shortcut (app-menu entry is still installed)
  --uninstall     Remove launcher, app-menu entry, icon, and Desktop shortcut
  -h, --help      Show help
```

Installed files:

| Path | Purpose |
| --- | --- |
| `~/.local/bin/jarvis-hud` | Launcher wrapper that runs this checkout with `.venv`. |
| `~/.local/share/applications/jarvis-hud.desktop` | Application-menu entry with an “Offline Mode” action. |
| `~/.local/share/icons/hicolor/scalable/apps/jarvis-hud.svg` | App icon. |
| `<Desktop>/jarvis-hud.desktop` | Desktop shortcut, when a Desktop folder exists. |
| `~/.config/jarvis-hud/.env` | Starter config, created once with mode `600`. |

`--uninstall` keeps your config, virtualenv, and repository. Remove those manually if you want a clean slate.

## Testing

The test suite covers configuration, URL/path validation, command risk rules, the offline planner, both LLM backends with mocked HTTP responses, terminal argv construction, file creation, desktop-entry resolution, YouTube parsing, and headless PyQt6 interaction flows.

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

The suite sets `QT_QPA_PLATFORM=offscreen` automatically in `tests/conftest.py`, so it does not open windows, browsers, or terminals. At the time of writing: **299 tests passing**.

## Project structure

```text
linux-jarvis-hud/
├── jarvis_hud/
│   ├── __init__.py          # version and app name
│   ├── __main__.py          # python -m jarvis_hud
│   ├── app.py               # QApplication bootstrap, CLI flags, single instance
│   ├── planner.py           # Gemini + OpenRouter backends, JSON extraction, fallback
│   ├── offline.py           # key-free natural-language parser and project templates
│   ├── actions.py           # action schema, validation, URL/path safety, risk rules
│   ├── executor.py          # launches apps/URLs/terminals, writes files, runs commands
│   ├── youtube.py           # top-result YouTube resolver
│   ├── config.py            # .env parsing and backend selection
│   ├── theme.py             # fonts and Qt stylesheet
│   ├── ui.py                # frameless HUD window, workers, confirmation panel
│   └── assets/jarvis.svg    # app icon / HUD logo
├── tests/                   # 299 unit, integration, and headless UI tests
├── docs/                    # screenshots
├── install_shortcut.sh      # installer / uninstaller
├── requirements.txt         # runtime dependencies
├── requirements-dev.txt     # runtime + pytest
├── pyproject.toml           # packaging metadata (pip install .)
├── .env.example             # annotated config template
├── LICENSE                  # MIT
└── README.md
```

## Troubleshooting

**The HUD isn't centered on Wayland.**

Wayland compositors generally do not let applications position their own top-level windows, so the compositor may place the HUD wherever it likes. Centering works on X11 and XWayland. If you are on Wayland and have XWayland available, try launching with `QT_QPA_PLATFORM=xcb jarvis-hud`.

**“No terminal emulator was found.”**

Install a terminal (for example `gnome-terminal`, `konsole`, `xfce4-terminal`, `kitty`, or `xterm`) or set `JARVIS_HUD_TERMINAL=your-terminal` in your environment or config file.

**“No desktop app or executable named … was found.”**

Use the executable name (`firefox`, `code`) or the app's `.desktop` display name. Run the app once from your app menu to confirm it is installed.

**An LLM request failed and the HUD fell back offline.**

The amber notice includes the reason: missing key, invalid key, rate limit/free quota, model not found, timeout, network error, or invalid JSON. Check your key and model in `~/.config/jarvis-hud/.env`, or set `JARVIS_BACKEND=offline` to skip LLM calls entirely.

**PyQt6 fails to start with an `xcb` platform plugin error.**

Install the missing XCB libraries. On Debian/Ubuntu:

```bash
sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libegl1
```

**`python3 -m venv` fails.**

Install your distro's venv package (for example `sudo apt install python3-venv`), or install the requirements system-wide and re-run `./install_shortcut.sh --no-venv`.

**The desktop shortcut won't launch on GNOME.**

Right-click the shortcut, choose **Allow Launching**, then try again. The application-menu entry works without this step.

**`jarvis-hud: command not found`.**

Add `~/.local/bin` to your `PATH`:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

**YouTube opened a search page instead of playing the top video.**

YouTube's page markup changed or the network request failed. JarvisHUD intentionally falls back to the search results page; click the top result to play.

**I moved the repository.**

Re-run `./install_shortcut.sh` from the new location to refresh the launcher and desktop entry.

## License

[MIT](LICENSE) © 2026 Vaibhav Keer

Built with [PyQt6](https://www.riverbankcomputing.com/software/pyqt/), [Google Gemini](https://ai.google.dev/), and [OpenRouter](https://openrouter.ai/).
