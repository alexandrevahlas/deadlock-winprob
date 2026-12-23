#!/bin/bash
# Double-click to start. The first time it installs uv, which runs the program, after asking.
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"

start() {
    if ! command -v uv > /dev/null; then
        printf "This needs uv, a free tool from astral.sh. Install it? [y/N] "
        read -r answer
        [[ $answer == [yY]* ]] || return
        curl -LsSf https://astral.sh/uv/install.sh | sh
        command -v uv > /dev/null || { echo "uv was not installed."; return; }
    fi
    echo "Starting. The first time takes a few minutes."
    uv run --frozen winprob start
    while [ $? -eq 75 ]; do  # updated: start again, the page is still open
        uv run --frozen winprob start --no-browser
    done
}

# One line, read before it runs, so that an update can change this file.
start; printf "Press Enter to close. "; read -r; exit
