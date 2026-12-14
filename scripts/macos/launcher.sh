#!/bin/bash
# The program of "Hugging Face Studio.app" from the disk image.
#
# The first start copies Python and a Git checkout of the app out of this bundle and runs scripts/install.py in a
# Terminal window, so the download of PyTorch and the models' libraries can be followed. Every later start opens the
# installed app. The installed folder is an ordinary Git installation: the update button in the app works on it as on
# any other, and models and results stay in it (see paths.home), so replacing this bundle touches none of them.
set -u

CONTENTS="$(cd "$(dirname "$0")/.." && pwd)"
APP="$(dirname "$CONTENTS")"
PLACE="${HUGGING_FACE_STUDIO_INSTALL:-$HOME/Library/Application Support/Hugging Face Studio}"
SOURCE="$PLACE/source"
PYTHON="$SOURCE/.venv/bin/python"
DONE="$PLACE/installed.txt"
LOG="$PLACE/install.log"
LOCK="$PLACE/installing.pid"

alert() {
  /usr/bin/osascript -e 'on run argv' -e 'display alert "Hugging Face Studio" message (item 1 of argv) as critical' \
    -e 'end run' "$1" >/dev/null 2>&1
}

if [ "$(/usr/bin/uname -m)" != "arm64" ]; then
  alert "This version needs a Mac with Apple Silicon (M1 or newer). Install from source as described on GitHub."
  exit 1
fi

installing() {
  [ -f "$LOCK" ] && /bin/kill -0 "$(/bin/cat "$LOCK" 2>/dev/null)" 2>/dev/null
}

if [ "${1:-}" != "--install" ]; then
  if [ -f "$DONE" ] && [ -x "$PYTHON" ]; then
    cd "$SOURCE" && exec "$PYTHON" -m hugging_face_studio
  fi
  if installing; then
    alert "Hugging Face Studio is being installed in a Terminal window. It opens when that is done."
    exit 0
  fi
  # Not installed yet: install in a Terminal window, which shows the progress and any error.
  script="$(/usr/bin/mktemp -d)/Install Hugging Face Studio.command"
  {
    echo '#!/bin/bash'
    [ -n "${HUGGING_FACE_STUDIO_INSTALL:-}" ] && printf 'export HUGGING_FACE_STUDIO_INSTALL=%q\n' "$PLACE"
    [ -n "${HUGGING_FACE_STUDIO_HOME:-}" ] && printf 'export HUGGING_FACE_STUDIO_HOME=%q\n' "$HUGGING_FACE_STUDIO_HOME"
    printf 'exec %q --install\n' "$CONTENTS/MacOS/$(basename "$0")"
  } > "$script"
  /bin/chmod +x "$script"
  /usr/bin/open -a Terminal "$script" || alert "Could not open Terminal to install. Run this file by hand: $script"
  exit 0
fi

# --- Install, in the Terminal window ---
fail() {
  echo
  echo "Installation failed: $1"
  echo "The log is in: $LOG"
  echo "Start Hugging Face Studio again to retry. Nothing is lost."
  read -r -p "Press Return to close."
  exit 1
}

# Copy a folder out of the bundle, without the quarantine mark of the download (-X), in one step.
take() {
  [ -e "$2" ] && return 0
  /bin/rm -rf "$2.partial"
  /bin/cp -RX "$CONTENTS/Resources/$1" "$2.partial" && /bin/mv "$2.partial" "$2"
}

echo "Installing Hugging Face Studio into"
echo "  $SOURCE"
echo "This downloads PyTorch and the libraries for local models, a few GB. It takes a few minutes."
echo
/bin/mkdir -p "$PLACE" || fail "cannot create $PLACE"
installing && fail "another installation is running"
echo $$ > "$LOCK"
trap '/bin/rm -f "$LOCK"' EXIT
take python "$PLACE/python" || fail "cannot copy Python"
take source "$SOURCE" || fail "cannot copy the app"
PYTHONUNBUFFERED=1 "$PLACE/python/bin/python3" "$SOURCE/scripts/install.py" 2>&1 | /usr/bin/tee "$LOG"
[ "${PIPESTATUS[0]}" = 0 ] || fail "see the lines above"
date > "$DONE"

echo
echo "Done. Hugging Face Studio opens now. You can close this window."
environment=()
[ -n "${HUGGING_FACE_STUDIO_INSTALL:-}" ] && environment+=(--env "HUGGING_FACE_STUDIO_INSTALL=$PLACE")
[ -n "${HUGGING_FACE_STUDIO_HOME:-}" ] && environment+=(--env "HUGGING_FACE_STUDIO_HOME=$HUGGING_FACE_STUDIO_HOME")
/usr/bin/open -n ${environment[@]+"${environment[@]}"} "$APP"  # bash 3.2 and set -u: no empty array
