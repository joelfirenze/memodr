#!/bin/sh
# Double-click this file to start Memodr on a Mac. Leave the window open while you use it.
cd "$(dirname "$0")" || exit 1
clear 2>/dev/null
echo ""
echo "  Starting Memodr…"

PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  p="$(command -v "$c" 2>/dev/null)" || continue
  # Apple's /usr/bin/python3 is only a placeholder until the developer tools are installed: don't run it then.
  if [ "$p" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then PY="$p"; break; fi
done

if [ -z "$PY" ]; then
  echo ""
  echo "  Memodr needs Python, which isn't on this Mac yet. It's free. Either:"
  echo ""
  echo "   • click Install in the box your Mac is about to show (\"command line developer tools\"), or"
  echo "   • download Python from python.org (opening now) and install it."
  echo ""
  echo "  When that's done, double-click Start Memodr again."
  echo ""
  xcode-select --install >/dev/null 2>&1
  open "https://www.python.org/downloads/"
  printf "  Press Return to close this window. "
  read -r _
  exit 1
fi

PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" -m memodr serve --open
