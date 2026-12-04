#!/usr/bin/env bash
# One-shot launcher: creates a virtualenv, installs deps, and starts früt Flow.
# Usage:  ./run.sh          (run the app)
#         ./run.sh --setup  (write config + show permissions)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
FLOWDICTATE_DIR="$HOME/.flowdictate"
VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
REQ="$SCRIPT_DIR/requirements.txt"
REQ_STAMP="$VENV_DIR/.requirements.sha256"

cd "$SCRIPT_DIR"

# Same floors the installers enforce; failing here is friendlier than a
# cryptic pip resolution error minutes later. mlx publishes wheels only for
# macOS 14+ (Sonoma); numpy/parakeet floors need Python 3.10+, and onnxruntime
# (via parakeet) publishes macOS wheels only up to 3.14, so on Homebrew's newest
# "python" (3.15) pip has nothing to install. 3.12 is what requirements.lock was
# verified on, so it is preferred whenever it is present.
MACOS_MAJOR="$(/usr/bin/sw_vers -productVersion | cut -d. -f1)"
if [ "${MACOS_MAJOR:-0}" -lt 14 ]; then
  echo "[run] früt Flow needs macOS 14 (Sonoma) or newer — this Mac runs" \
       "$(/usr/bin/sw_vers -productVersion)." >&2
  exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "[run] Homebrew is not installed. Install it from https://brew.sh," \
       "or use 'Install frut Flow.command' which sets everything up." >&2
  exit 1
fi

# PortAudio is the native library sounddevice binds to. Check for the library
# file first: `brew list` boots Ruby (~1s) and used to run on EVERY launch.
BREW_PREFIX="$(brew --prefix 2>/dev/null || echo /opt/homebrew)"
if [ ! -e "$BREW_PREFIX/opt/portaudio/lib/libportaudio.dylib" ] &&
   ! brew list portaudio >/dev/null 2>&1; then
  echo "[run] installing portaudio via Homebrew..."
  brew install portaudio
fi

PY_MIN=3.10          # inclusive
PY_MAX=3.15          # exclusive: no onnxruntime wheels for it yet
PIP_VERSION=26.2.2   # pinned rather than "latest"; supports Python 3.10-3.15

# Exit 0 if interpreter $1 runs and is a supported version (PY_MIN <= v < PY_MAX).
python_supported() {
  "$1" - "$PY_MIN" "$PY_MAX" >/dev/null 2>&1 <<'PY'
import sys
lo, hi = (tuple(int(p) for p in a.split(".")) for a in sys.argv[1:3])
raise SystemExit(0 if lo <= sys.version_info[:2] < hi else 1)
PY
}

python_version() {
  "$1" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || echo "unknown"
}

# Print the first supported interpreter, 3.12 first. FRUTFLOW_PYTHON is how the
# installers hand over the python@3.12 they just installed; .runtime/ holds a
# standalone Python that some installs keep next to the code.
find_python() {
  local cand
  for cand in \
      "${FRUTFLOW_PYTHON:-}" \
      "$SCRIPT_DIR/.runtime/bin/python3" \
      /opt/homebrew/opt/python@3.12/bin/python3.12 \
      /usr/local/opt/python@3.12/bin/python3.12 \
      /opt/homebrew/bin/python3.12 \
      /usr/local/bin/python3.12 \
      "$(command -v python3.12 2>/dev/null || true)" \
      "$(command -v python3 2>/dev/null || true)" \
      "$(command -v python3.13 2>/dev/null || true)" \
      "$(command -v python3.14 2>/dev/null || true)" \
      "$(command -v python3.11 2>/dev/null || true)" \
      "$(command -v python3.10 2>/dev/null || true)"; do
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    if python_supported "$cand"; then
      printf '%s\n' "$cand"
      return 0
    fi
    if [ "$cand" = "${FRUTFLOW_PYTHON:-}" ]; then
      echo "[run] ignoring FRUTFLOW_PYTHON=$cand: it is Python" \
           "$(python_version "$cand"), outside 3.10-3.14." >&2
    fi
  done
  return 1
}

# Never rebuild a venv that works: one on a supported Python is kept as it is,
# whatever interpreter it was made from.
if [ ! -x "$VENV_PY" ] || ! python_supported "$VENV_PY"; then
  # Look for an interpreter BEFORE removing anything, so a failed lookup leaves
  # the old venv where it was.
  if ! PYTHON="$(find_python)"; then
    found="not installed"
    command -v python3 >/dev/null 2>&1 && found="$(python_version python3)"
    echo "[run] früt Flow needs Python 3.10 to 3.14 (3.12 recommended); python3 on" >&2
    echo "      this Mac is $found. Older than 3.10 lacks what the speech packages" >&2
    echo "      need, and 3.15+ has no onnxruntime build yet. Install 3.12 with:" >&2
    echo "        brew install python@3.12   (then re-run ./run.sh)" >&2
    exit 1
  fi
  if [ -x "$VENV_PY" ]; then
    echo "[run] existing virtualenv runs Python $(python_version "$VENV_PY")," \
         "which früt Flow does not support; recreating it..."
    rm -rf "$VENV_DIR"
  elif [ -e "$VENV_DIR" ] || [ -L "$VENV_DIR" ]; then
    echo "[run] existing virtualenv is stale; recreating..."
    rm -rf "$VENV_DIR"
  fi
  echo "[run] creating virtualenv with Python $(python_version "$PYTHON") ($PYTHON)..."
  "$PYTHON" -m venv "$VENV_DIR"
fi

# Prefer the lock file (exact, verified-together versions) when this venv's
# Python is the one it was frozen for; otherwise fall back to the ">=" floors in
# requirements.txt, which is what every install used to get.
REQ_FILE="$REQ"
LOCK="$SCRIPT_DIR/requirements.lock"
if [ -f "$LOCK" ]; then
  LOCK_PY="$(/usr/bin/sed -n 's/^# python: *//p' "$LOCK" | /usr/bin/head -n 1)"
  VENV_PY_VER="$("$VENV_PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  if [ -n "$LOCK_PY" ] && [ "$LOCK_PY" = "$VENV_PY_VER" ]; then
    REQ_FILE="$LOCK"
  else
    echo "[run] requirements.lock is for Python ${LOCK_PY:-?} but this venv runs" \
         "$VENV_PY_VER — using the requirements.txt floors instead."
  fi
fi

REQ_HASH="$(/usr/bin/shasum -a 256 "$REQ_FILE" | /usr/bin/awk '{print $1}')"
if [ ! -f "$REQ_STAMP" ] || [ "$(cat "$REQ_STAMP")" != "$REQ_HASH" ]; then
  echo "[run] installing python deps from $(basename "$REQ_FILE")..."
  "$VENV_PY" -m pip install --quiet "pip==$PIP_VERSION"
  "$VENV_PY" -m pip install --quiet -r "$REQ_FILE"
  printf '%s\n' "$REQ_HASH" > "$REQ_STAMP"
else
  echo "[run] python deps already match $(basename "$REQ_FILE")"
fi

umask 077
mkdir -p "$FLOWDICTATE_DIR"
chmod 700 "$FLOWDICTATE_DIR"

exec "$VENV_PY" "$SCRIPT_DIR/flow.py" "$@"
