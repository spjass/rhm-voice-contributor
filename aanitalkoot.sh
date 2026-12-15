#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$(uname -sm)" in
  "Darwin arm64") gpu=mps ;;
  "Linux x86_64") gpu=nvidia ;;
  *) echo "Tarvitset Apple Silicon -Macin tai Linux x86_64 -koneen." >&2; exit 1 ;;
esac
if [ "$(id -u)" = 0 ]; then
  echo "Asenna ja käytä sovellusta tavallisena käyttäjänä." >&2
  exit 1
fi
python=.venv/bin/python
case "${1:-}" in
  install)
    interpreter=
    # Prefer the user-selected interpreter. A working Tk installation is required.
    for candidate in "${PYTHON:-}" python3.12 python3.11 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 python3; do
      if [ -n "$candidate" ] && "$candidate" -c 'import sys,tkinter,venv; assert sys.version_info[:2] in ((3,11),(3,12))' 2>/dev/null; then
        interpreter=$candidate
        break
      fi
    done
    if [ -z "$interpreter" ]; then
      echo "Python 3.11 tai 3.12 ja Tk puuttuvat. Katso README.md." >&2
      exit 1
    fi
    echo "Asennetaan Python-paketit ja puhemalli tähän kansioon. Lataus on useita gigatavuja."
    printf 'Jatketaanko? [k/E] '
    read -r answer
    case "$answer" in k|K|y|Y) ;; *) exit 0 ;; esac
    "$interpreter" -m venv .venv
    "$python" -m pip install --no-cache-dir --upgrade pip
    "$python" install.py "$gpu"
    echo "Valmis. Tee ensin paikallinen testi."
    ;;
  uninstall)
    exec "$python" -B uninstall.py
    ;;
  test|start)
    if [ ! -x "$python" ]; then
      echo "Asenna ensin komennolla sh aanitalkoot.sh install" >&2
      exit 1
    fi
    if [ "$1" = test ]; then
      exec "$python" check_gpu.py
    fi
    if [ -f .aanitalkoot-package ]; then exec "$python" launcher.py; fi
    exec "$python" contributor.pyw
    ;;
  *) echo "Käyttö: sh aanitalkoot.sh install|test|start|uninstall" >&2; exit 1 ;;
esac
