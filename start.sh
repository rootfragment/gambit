#!/usr/bin/env bash
# Sets up (first run only) and launches the chess review app.
# Keep this file in the same folder as chess_review.py.

set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$DIR/.venv"
APP="$DIR/gambit.py"

export PATH="$PATH:/usr/games"

if [ ! -f "$APP" ]; then
    echo "Could not find chess_review.py in $DIR"
    echo "Put it in the same folder as this script."
    exit 1
fi

# ---- system packages (only installs what is missing) ----
MISSING=""

command -v stockfish >/dev/null 2>&1 || MISSING="$MISSING stockfish"
python3 -c "import tkinter" >/dev/null 2>&1 || MISSING="$MISSING python3-tk"
python3 -c "import venv, ensurepip" >/dev/null 2>&1 || MISSING="$MISSING python3-venv"

if [ -n "$MISSING" ]; then
    echo "Installing missing packages:$MISSING"
    sudo apt update
    sudo apt install -y $MISSING
fi

# ---- virtual environment ----
if [ ! -x "$VENV/bin/python" ]; then
    echo "Creating Python environment..."
    rm -rf "$VENV"
    python3 -m venv "$VENV"
fi

# ---- python-chess ----
if ! "$VENV/bin/python" -c "import chess" >/dev/null 2>&1; then
    echo "Installing the chess library..."
    "$VENV/bin/pip" install --quiet chess
fi

# ---- launch ----
exec "$VENV/bin/python" "$APP"
