#!/usr/bin/env bash
#
# install_shortcut.sh — install JarvisHUD's launcher, app-menu entry, icon,
# optional desktop shortcut, and a starter config file.
#
# The launcher points at this checkout, so `git pull` keeps it up to date.
# Re-run this script after moving the repository.

set -euo pipefail

APP_NAME="JarvisHUD"
APP_ID="jarvis-hud"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$SCRIPT_DIR"
VENV_DIR="$PROJECT_DIR/.venv"

BIN_DIR="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPLICATIONS_DIR="$DATA_HOME/applications"
ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"
CONFIG_DIR="$HOME/.config/jarvis-hud"
ENV_FILE="$CONFIG_DIR/.env"

WRAPPER="$BIN_DIR/$APP_ID"
DESKTOP_FILE="$APPLICATIONS_DIR/$APP_ID.desktop"
ICON_FILE="$ICON_DIR/$APP_ID.svg"
ASSET_ICON="$PROJECT_DIR/jarvis_hud/assets/jarvis.svg"

USE_VENV=1
CREATE_DESKTOP=1
UNINSTALL=0

if [[ -t 1 ]]; then
  C_BOLD=$'\033[1m'
  C_CYAN=$'\033[36m'
  C_GREEN=$'\033[32m'
  C_YELLOW=$'\033[33m'
  C_RED=$'\033[31m'
  C_DIM=$'\033[2m'
  C_RESET=$'\033[0m'
else
  C_BOLD="" C_CYAN="" C_GREEN="" C_YELLOW="" C_RED="" C_DIM="" C_RESET=""
fi

info() { printf '%s==>%s %s\n' "$C_CYAN$C_BOLD" "$C_RESET" "$*"; }
ok()   { printf '%s  ✓%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
warn() { printf '%s  !%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$C_RED$C_BOLD" "$C_RESET" "$*" >&2; exit 1; }

usage() {
  cat <<EOF
${C_BOLD}${APP_NAME} installer${C_RESET}

Usage:
  ./install_shortcut.sh [options]

Options:
  --no-venv       Use the system Python instead of creating .venv
                  (PyQt6 and requests must already be installed)
  --no-desktop    Do not create a shortcut on the Desktop
                  (the application-menu entry is still installed)
  --uninstall     Remove the launcher, app-menu entry, icon, and desktop shortcut
  -h, --help      Show this help and exit

What gets installed:
  $WRAPPER
  $DESKTOP_FILE
  $ICON_FILE
  $ENV_FILE  (created once, never overwritten)

The launcher points at:
  $PROJECT_DIR
EOF
}

while (($#)); do
  case "$1" in
    --no-venv)     USE_VENV=0 ;;
    --no-desktop)  CREATE_DESKTOP=0 ;;
    --uninstall)   UNINSTALL=1 ;;
    -h|--help)     usage; exit 0 ;;
    *)             printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

desktop_exec_quote() {
  # Quote one argument for the Exec= key of a .desktop file.
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  value="${value//\`/\\\`}"
  value="${value//\$/\\\$}"
  value="${value//%/%%}"
  printf '"%s"' "$value"
}

refresh_desktop_database() {
  if command -v update-desktop-database >/dev/null 2>&1 && [[ -d "$APPLICATIONS_DIR" ]]; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
  fi
}

desktop_dirs() {
  local dir=""
  if command -v xdg-user-dir >/dev/null 2>&1; then
    dir="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
  fi
  if [[ -z "$dir" || "$dir" == "$HOME" ]]; then
    dir="$HOME/Desktop"
  fi
  printf '%s\n' "$dir"
  if [[ "$dir" != "$HOME/Desktop" ]]; then
    printf '%s\n' "$HOME/Desktop"
  fi
}

uninstall() {
  info "Uninstalling ${APP_NAME}..."
  local removed=0 path
  for path in "$WRAPPER" "$DESKTOP_FILE" "$ICON_FILE"; do
    if [[ -e "$path" || -L "$path" ]]; then
      rm -f "$path"
      ok "Removed $path"
      removed=$((removed + 1))
    fi
  done

  local desktop_dir
  while IFS= read -r desktop_dir; do
    [[ -n "$desktop_dir" ]] || continue
    path="$desktop_dir/$APP_ID.desktop"
    if [[ -e "$path" || -L "$path" ]]; then
      rm -f "$path"
      ok "Removed $path"
      removed=$((removed + 1))
    fi
  done < <(desktop_dirs)

  refresh_desktop_database

  if (( removed == 0 )); then
    warn "Nothing was installed in the usual locations."
  fi
  printf '\n%s%s is uninstalled.%s Kept your config (%s), virtualenv, and this repository.\n' \
    "$C_GREEN" "$APP_NAME" "$C_RESET" "$ENV_FILE"
  printf 'To remove the checkout too: rm -rf %q\n' "$PROJECT_DIR"
}

if (( UNINSTALL )); then
  uninstall
  exit 0
fi

[[ -f "$PROJECT_DIR/requirements.txt" ]] || die "requirements.txt not found next to this script."
[[ -f "$ASSET_ICON" ]] || die "Icon asset not found: $ASSET_ICON"
command -v python3 >/dev/null 2>&1 || die "python3 was not found on PATH."

printf '\n%s%s installer%s\n' "$C_BOLD$C_CYAN" "$APP_NAME" "$C_RESET"
printf '%sRepository:%s %s\n\n' "$C_DIM" "$C_RESET" "$PROJECT_DIR"

# ---------------------------------------------------------------------------
# 1. Python environment and dependencies
# ---------------------------------------------------------------------------
if (( USE_VENV )); then
  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    info "Creating virtual environment at $VENV_DIR"
    python3 -m venv "$VENV_DIR" || die \
      "Could not create a virtual environment. On Debian/Ubuntu install python3-venv, or re-run with --no-venv."
  else
    info "Using existing virtual environment at $VENV_DIR"
  fi
  PYTHON_BIN="$VENV_DIR/bin/python"
  info "Installing dependencies (PyQt6, requests)..."
  "$PYTHON_BIN" -m pip install --quiet --disable-pip-version-check -r "$PROJECT_DIR/requirements.txt" || die \
    "Dependency installation failed. Check your network connection and try again."
else
  PYTHON_BIN="$(command -v python3)"
  info "Using system Python at $PYTHON_BIN"
  if ! "$PYTHON_BIN" -c 'import PyQt6.QtWidgets, requests' >/dev/null 2>&1; then
    die "PyQt6 and requests are required for --no-venv. Install requirements.txt first (pip install -r requirements.txt)."
  fi
fi

if ! "$PYTHON_BIN" -c 'import PyQt6.QtWidgets, PyQt6.QtSvg, requests' >/dev/null 2>&1; then
  die "Python dependencies could not be imported with $PYTHON_BIN."
fi
ok "Python environment ready ($("$PYTHON_BIN" --version 2>&1))"

# ---------------------------------------------------------------------------
# 2. Launcher, icon, and config
# ---------------------------------------------------------------------------
mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR" "$ICON_DIR" "$CONFIG_DIR"

info "Creating launcher at $WRAPPER"
{
  printf '%s\n' '#!/usr/bin/env bash'
  printf '%s\n' 'set -euo pipefail'
  printf 'PROJECT_DIR=%q\n' "$PROJECT_DIR"
  printf 'PYTHON_BIN=%q\n' "$PYTHON_BIN"
  printf '%s\n' 'if [[ ! -x "$PYTHON_BIN" ]]; then'
  printf '%s\n' '  echo "JarvisHUD: Python environment is missing at $PYTHON_BIN. Re-run install_shortcut.sh." >&2'
  printf '%s\n' '  exit 1'
  printf '%s\n' 'fi'
  printf '%s\n' 'if [[ ! -d "$PROJECT_DIR/jarvis_hud" ]]; then'
  printf '%s\n' '  echo "JarvisHUD: project folder is missing at $PROJECT_DIR. Re-run install_shortcut.sh from the repository." >&2'
  printf '%s\n' '  exit 1'
  printf '%s\n' 'fi'
  printf '%s\n' 'cd "$PROJECT_DIR"'
  printf '%s\n' 'exec "$PYTHON_BIN" -m jarvis_hud "$@"'
} > "$WRAPPER"
chmod 755 "$WRAPPER"
ok "Launcher installed"

install -m 644 "$ASSET_ICON" "$ICON_FILE"
ok "Icon installed"

if [[ ! -f "$ENV_FILE" ]]; then
  cat > "$ENV_FILE" <<'EOF'
# JarvisHUD configuration
#
# Add at least one free API key to enable AI planning. With no keys,
# JarvisHUD uses its built-in offline parser (no network calls).
#
# Gemini — free key at https://aistudio.google.com/apikey
# GEMINI_API_KEY=
#
# OpenRouter — free key at https://openrouter.ai/keys
# OPENROUTER_API_KEY=
#
# Backend: auto | gemini | openrouter | offline
# auto tries Gemini, then OpenRouter, then falls back offline.
# JARVIS_BACKEND=auto
#
# Optional overrides
# GEMINI_MODEL=gemini-3-flash-preview
# OPENROUTER_MODEL=openrouter/free
# JARVIS_TIMEOUT=30
EOF
  chmod 600 "$ENV_FILE"
  ok "Starter config created at $ENV_FILE (permissions 600)"
else
  ok "Keeping existing config at $ENV_FILE"
fi

# ---------------------------------------------------------------------------
# 3. Application-menu entry and optional Desktop shortcut
# ---------------------------------------------------------------------------
EXEC_LINE="$(desktop_exec_quote "$WRAPPER")"
info "Installing application-menu entry"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=JarvisHUD
GenericName=AI Command Launcher
Comment=Spotlight-style AI command launcher for Linux
Exec=$EXEC_LINE
Icon=$ICON_FILE
Terminal=false
Categories=Utility;Accessibility;
Keywords=Jarvis;AI;Launcher;Spotlight;Command;Assistant;
StartupNotify=false
Actions=Offline;

[Desktop Action Offline]
Name=Start in Offline Mode
Exec=$EXEC_LINE --offline
EOF
chmod 644 "$DESKTOP_FILE"
refresh_desktop_database
ok "Application-menu entry installed"

if (( CREATE_DESKTOP )); then
  DESKTOP_DIR="$(desktop_dirs | head -n 1)"
  if [[ -n "$DESKTOP_DIR" && -d "$DESKTOP_DIR" ]]; then
    SHORTCUT="$DESKTOP_DIR/$APP_ID.desktop"
    cp "$DESKTOP_FILE" "$SHORTCUT"
    chmod 755 "$SHORTCUT"
    if command -v gio >/dev/null 2>&1; then
      gio set "$SHORTCUT" metadata::trusted true >/dev/null 2>&1 || true
    fi
    ok "Desktop shortcut created at $SHORTCUT"
    printf '%s    (On GNOME, right-click it and choose "Allow Launching" if prompted.)%s\n' "$C_DIM" "$C_RESET"
  else
    warn "No Desktop folder found; skipped the desktop shortcut."
  fi
fi

# ---------------------------------------------------------------------------
# 4. Smoke-test the launcher (--version does not open a window)
# ---------------------------------------------------------------------------
INSTALLED_VERSION="$("$WRAPPER" --version 2>/dev/null || true)"
if [[ -n "$INSTALLED_VERSION" ]]; then
  ok "Launcher check passed: $INSTALLED_VERSION"
else
  warn "The launcher was installed but '--version' failed. Try: $WRAPPER --version"
fi

printf '\n%s%s is ready.%s\n\n' "$C_GREEN$C_BOLD" "$APP_NAME" "$C_RESET"
printf '  Launch from your app menu (search "%s"), the Desktop shortcut,\n' "$APP_NAME"
printf '  or run:  %s%s%s\n\n' "$C_BOLD" "$APP_ID" "$C_RESET"

if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  printf '%s  !%s %s is not on your PATH. Add this to ~/.bashrc (or ~/.zshrc):\n' \
    "$C_YELLOW" "$C_RESET" "$BIN_DIR"
  printf '      export PATH="%s:$PATH"\n\n' "$BIN_DIR"
fi

printf '  Config (optional API keys): %s\n' "$ENV_FILE"
printf '  Add a free key from https://aistudio.google.com/apikey or https://openrouter.ai/keys\n'
printf '  No key? Just type "open firefox" or "play lofi hip hop on YouTube" — offline mode works.\n\n'
printf '  Tip: bind %s to a keyboard shortcut in your desktop settings.\n' "$BIN_DIR/$APP_ID"
printf '  Uninstall later with: %s --uninstall\n\n' "$PROJECT_DIR/install_shortcut.sh"
