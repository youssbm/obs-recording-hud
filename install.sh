#!/usr/bin/env sh
# One-command installer for macOS and Linux:   sh install.sh
cd "$(dirname "$0")" || exit 1
echo
echo " OBS Recording HUD - installer"
echo " ------------------------------"
echo " Please quit OBS completely first (it rewrites its settings on exit)."
printf " Press Enter to continue... "
read -r _
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 was not found. Install Python 3.10+ (macOS: brew install python; Debian/Ubuntu: sudo apt install python3 python3-pip)."
  exit 1
fi
python3 install.py --register || exit 1
echo
echo " Last step in OBS: Tools > WebSocket Server Settings > tick 'Enable WebSocket server'."
echo " Then start OBS - the pill appears at the top of your screen. Press F9 to hide/show it."
