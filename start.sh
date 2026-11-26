#!/usr/bin/env bash
# Linux / macOS 一键启动：创建虚拟环境、安装依赖、启动机器人。
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERROR] python3 not found. Install Python 3.10+ first."
    exit 1
fi

if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "[ERROR] Python 3.10 or newer is required."
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "[1/3] Creating virtual environment ..."
    python3 -m venv .venv
fi

ensure_pip() {
    if .venv/bin/python -m pip --version >/dev/null 2>&1; then
        return 0
    fi
    echo "[WARN] pip is missing in .venv, bootstrapping ..."
    .venv/bin/python -m ensurepip --upgrade >/dev/null 2>&1 || true
    if .venv/bin/python -m pip --version >/dev/null 2>&1; then
        return 0
    fi
    echo "[WARN] ensurepip failed, downloading get-pip.py ..."
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL https://bootstrap.pypa.io/get-pip.py -o get-pip.py || return 1
    elif command -v wget >/dev/null 2>&1; then
        wget -q https://bootstrap.pypa.io/get-pip.py -O get-pip.py || return 1
    else
        echo "[ERROR] curl/wget not found; cannot bootstrap pip."
        return 1
    fi
    if ! .venv/bin/python get-pip.py; then
        rm -f get-pip.py
        return 1
    fi
    rm -f get-pip.py
    .venv/bin/python -m pip --version >/dev/null 2>&1
}

ensure_pip || exit 1

echo "[2/3] Checking dependencies ..."
if ! .venv/bin/python -c 'import discord, yaml, dotenv, aiohttp_socks, tzdata' >/dev/null 2>&1; then
    echo "Installing dependencies, the first run may take a few minutes ..."
    .venv/bin/python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
fi

if [ ! -f "config.yaml" ] && [ -f "config.example.yaml" ]; then
    cp config.example.yaml config.yaml
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp .env.example .env
    echo
    echo "[SETUP] Created .env from the template."
    echo "        Fill in DISCORD_TOKEN, save, then run ./start.sh again."
    echo "        Example: nano .env"
    exit 0
fi

echo "[3/3] Starting bot ..."
echo "       Proxy: see config.yaml (default 127.0.0.1:10808)"
echo "       Press Ctrl+C to stop."
echo
exec .venv/bin/python run.py "$@"
