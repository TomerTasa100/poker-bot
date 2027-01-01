#!/bin/sh
# Opens the running table to people outside this Mac, through a temporary Cloudflare link.
#
#     .venv/bin/python play.py     # first, in another terminal
#     ./share.sh                   # prints a https://....trycloudflare.com link to send
#
# Anyone who has the link can play. It works while this script runs, and Ctrl+C closes it.
# Every run gives a new link. The Mac is kept awake meanwhile, but not with its lid closed.
# Needs cloudflared: brew install cloudflared
set -e
PORT="${1:-8777}"
command -v cloudflared >/dev/null || { echo "cloudflared is missing. Install it with: brew install cloudflared"; exit 1; }
curl -sf -o /dev/null "http://127.0.0.1:$PORT/" || {
    echo "No table answers on port $PORT. Start it first in another terminal: .venv/bin/python play.py"
    exit 1
}
echo "Opening a link to the table on port $PORT. The link appears below in a moment. Ctrl+C closes it."
exec caffeinate -is cloudflared tunnel --url "http://127.0.0.1:$PORT"
