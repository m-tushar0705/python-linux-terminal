#!/bin/bash
# ══════════════════════════════════════════════
#  Linux Web Terminal - Auto Installer & Runner
#  Run this on your Linux server:
#     chmod +x start.sh
#     ./start.sh
# ══════════════════════════════════════════════

set -e

echo "╔══════════════════════════════════════╗"
echo "║   Linux Web Terminal - Setup         ║"
echo "╚══════════════════════════════════════╝"

# Check Python3
if ! command -v python3 &> /dev/null; then
    echo "[!] Python3 not found. Installing..."
    sudo apt-get update -qq && sudo apt-get install -y python3 python3-pip python3-venv
fi

echo "[✓] Python3: $(python3 --version)"

# Create virtual environment
if [ ! -d "venv" ]; then
    echo "[*] Creating virtual environment..."
    python3 -m venv venv
fi

# Activate venv
source venv/bin/activate

# Install dependencies
echo "[*] Installing dependencies..."
pip install -q -r requirements.txt

echo ""
echo "╔══════════════════════════════════════╗"
echo "║   Starting Web Terminal on port 5000 ║"
echo "╚══════════════════════════════════════╝"
echo ""
echo "   Open browser: http://$(hostname -I | awk '{print $1}'):5000"
echo ""
echo "   Press Ctrl+C to stop"
echo ""

python3 app.py
