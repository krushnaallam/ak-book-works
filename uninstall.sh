#!/bin/zsh
# Removes AK Book Works. Your audiobooks (Music/AK Book Works) and Markdown (Documents/AK Book Works) are kept.
set -euo pipefail
ROOT="${AKBW_HOME:-$HOME/Library/Application Support/AK Book Works}"
APP="/Applications/AK Book Works.app"
[[ -f "$ROOT/installed_app.txt" ]] && APP="$(<"$ROOT/installed_app.txt")"
[[ "${ROOT:t}" == "AK Book Works" && "${APP:t}" == "AK Book Works.app" ]] || { print "Unexpected folder names – nothing was removed."; exit 1; }
pgrep -f "$APP/Contents/MacOS" >/dev/null 2>&1 && { print "Please quit AK Book Works first."; exit 1; }
[[ -O "$APP" ]] || APP=""   # not there, or another person's copy: leave it alone
print "This removes:"
[[ -z "$APP" ]] || print "  $APP"
print "  $ROOT   (the app's files, voices, settings and queue)"
AGENT="$HOME/Library/LaunchAgents/com.akbookworks.autosync.plist"
[[ -f "$AGENT" ]] && print "  $AGENT   (the auto-folder helper)"
print "Your finished audiobooks and Markdown files are kept."
[[ -d "$ROOT/models/huggingface" ]] || print "(A Hugging Face sign-in from an older version stays in ~/.cache/huggingface.)"
read -q "?Remove AK Book Works? (y/n) " || { print "\nNothing was removed."; exit 0; }
print
if [[ -f "$AGENT" ]]; then
  launchctl bootout "gui/$(id -u)/com.akbookworks.autosync" 2>/dev/null || true
  rm -f "$AGENT"
fi
[[ -z "$APP" ]] || rm -rf "$APP"
rm -rf "$ROOT"
print "✓ Removed."
