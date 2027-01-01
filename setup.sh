#!/bin/sh
# Builds the Rust engine and installs it, with PokerKit for the tests, into .venv.
# Needs uv, and Rust from `brew install rustup` or https://rustup.rs
set -e
cd "$(dirname "$0")"
command -v cargo >/dev/null || PATH="$(brew --prefix rustup)/bin:$PATH"
uv sync
