#!/bin/zsh
# AK Book Works – install or upgrade (Apple silicon Mac, macOS 15 or later).
#
#   zsh install.sh
#
# Everything goes into  ~/Library/Application Support/AK Book Works  and the app into Applications.
# No admin password and no developer tools are needed. Running it again upgrades the app;
# your settings, queue, voices and finished files are never touched.
set -euo pipefail
SRC="${0:A:h}"
ROOT="${AKBW_HOME:-$HOME/Library/Application Support/AK Book Works}"   # (the two AKBW_ settings are for testing)
APPS="${AKBW_APPS:-/Applications}"
NAME="AK Book Works"
UV_VERSION="0.13.10"
UV_SHA256="e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d"
PYTHON_VERSION="3.12.16"

say()  { print -r -- "$*"; }
stop() { print -r -- "✗ $*" >&2; exit 1; }

[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || stop "$NAME needs a Mac with an Apple chip (M1 or newer)."
MACOS="$(sw_vers -productVersion)"
(( ${MACOS%%.*} >= 15 )) || stop "$NAME needs macOS 15 (Sequoia) or later. This Mac has macOS $MACOS."
[[ -f "$SRC/app/app.py" ]] || stop "The app folder is missing next to install.sh. Please download the whole project."
if [[ ! -d "$ROOT/env" ]]; then
  FREE_GB=$(( $(df -k "$HOME" | awk 'NR==2 {print $4}') / 1048576 ))
  (( FREE_GB >= 6 )) || stop "About 6 GB of free disk space is needed; this Mac has $FREE_GB GB free."
fi
# an account that can't change Applications, or another person's copy is there: use this person's own Applications
if [[ ! -w "$APPS" || ( -e "$APPS/$NAME.app" && ! -O "$APPS/$NAME.app" ) ]]; then
  APPS="$HOME/Applications"
  mkdir -p "$APPS"
fi
APP="$APPS/$NAME.app"

if pgrep -f "$APP/Contents/MacOS" >/dev/null 2>&1; then
  stop "$NAME is open. Please quit it first, then run this again."
fi

say "Installing $NAME $(<"$SRC/app/VERSION")"
if [[ ! -d "$ROOT/app" ]]; then   # a first install keeps the voices and the sign-in inside the app's own folder
  mkdir -p "$ROOT/models/huggingface"
fi
mkdir -p "$ROOT"/{app,data,models,bootstrap/bin}
print -r -- "$APP" > "$ROOT/installed_app.txt"   # where the app goes (also read by branding.py and uninstall.sh)
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

UV="$ROOT/bootstrap/bin/uv"
if [[ ! -x "$UV" || "$("$UV" --version 2>/dev/null | awk '{print $2}')" != "$UV_VERSION" ]]; then
  say "→ Getting the installer tool (uv)"
  curl -fL --retry 3 -sS -o "$TMP/uv.tar.gz" \
    "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-aarch64-apple-darwin.tar.gz"
  [[ "$(shasum -a 256 "$TMP/uv.tar.gz" | awk '{print $1}')" == "$UV_SHA256" ]] || stop "The uv download is damaged. Please try again."
  tar -xzf "$TMP/uv.tar.gz" -C "$TMP"
  install -m 755 "$TMP/uv-aarch64-apple-darwin/uv" "$UV"
fi

export UV_PYTHON_INSTALL_DIR="$ROOT/python" UV_CACHE_DIR="$ROOT/bootstrap/cache" UV_NO_CONFIG=1
READY="$ROOT/env/.complete"   # only there when every tool went in; otherwise start that part again
if [[ ! -x "$ROOT/env/bin/python" || ! -f "$READY" ]]; then
  rm -rf "$ROOT/env"
  say "→ Getting Python (only for this app)"
  "$UV" python install --quiet --no-bin "$PYTHON_VERSION"
  "$UV" venv --quiet --managed-python --python "$PYTHON_VERSION" "$ROOT/env"
fi
PY="$ROOT/env/bin/python"

if [[ -f "$READY" ]]; then
  say "→ Checking the tools it needs"
else
  say "→ Installing the tools it needs (about 500 MB to download – this takes a few minutes)"
fi
rm -f "$READY"
"$UV" pip install --quiet --only-binary :all: --no-binary proxy-tools --require-hashes --python "$PY" -r "$SRC/app/requirements.lock"
touch "$READY"

if [[ "$SRC" != "$ROOT" ]]; then
  say "→ Copying the app"
  rsync -a --delete --exclude __pycache__ --exclude .DS_Store "$SRC/app/" "$ROOT/app/"
fi

"$PY" "$ROOT/app/vs_models.py" voices \
  || say "! Not all voices could be downloaded now. The app will download them the first time you use them."

say "→ Building the app"
cd "$ROOT/app"
"$PY" -c "import branding; branding.logo_path(); branding.build_icns()"
"$PY" setup.py -q py2app --dist-dir "$TMP/dist" --bdist-base "$TMP/build" > "$TMP/build.log" 2>&1 \
  || { tail -20 "$TMP/build.log" >&2; stop "The app could not be built."; }
rm -rf "$APP"
ditto "$TMP/dist/$NAME.app" "$APP"
"$PY" -c "import branding; branding.apply_icon_to_app()"
rm -rf "$ROOT/bootstrap/cache"   # the downloaded packages are no longer needed

say ""
if [[ "$APPS" == "$HOME/Applications" ]]; then
  say "✓ $NAME $(<VERSION) is ready. It's in the Applications folder inside your home folder – opening that now."
  open -R "$APP" || true
else
  say "✓ $NAME $(<VERSION) is ready. Open it from Applications or Spotlight."
fi
