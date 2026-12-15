#!/bin/sh
# Double-click this file to start Memodr on a Mac. Leave the window open while you use it.
cd "$(dirname "$0")" || exit 1
clear 2>/dev/null
echo ""
echo "  Starting Memodr…"

stop() {  # say what's wrong, wait for Return, and close
  echo ""
  printf "%s\n" "$@"
  echo ""
  printf "  Press Return to close this window. "
  read -r _
  exit 1
}

# Opened from inside the ZIP, or only some of the files came across
if [ ! -f "memodr/__init__.py" ]; then
  stop "  Memodr's files aren't all here." \
       "  Double-click the ZIP you downloaded to unpack it, open the folder that appears," \
       "  and double-click Start Memodr in there."
fi
# A place Memodr can't save to (a disk image, a read-only folder)
if [ ! -w . ]; then
  stop "  Memodr can't save anything in this folder:" "  $PWD" \
       "  Move the whole Memodr folder somewhere of your own, such as Documents," \
       "  then double-click Start Memodr in its new place."
fi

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
  if xcode-select --install >/dev/null 2>&1; then
    stop "  Memodr needs Python, which isn't on this Mac yet. It's free, and your Mac can add it:" \
         "" \
         "   1. In the box your Mac is showing (about \"command line developer tools\"), click Install." \
         "      It takes a few minutes." \
         "   2. When it says it's done, double-click Start Memodr again." \
         "" \
         "  (No box? Download Python from https://www.python.org/downloads/ and install it instead.)"
  else
    open "https://www.python.org/downloads/"
    stop "  Memodr needs Python 3.9 or newer, which isn't on this Mac yet. It's free:" \
         "" \
         "   1. On the page that just opened, click the yellow Download Python button." \
         "   2. Open what it downloads and follow the steps." \
         "   3. Double-click Start Memodr again."
  fi
fi

PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}" "$PY" -m memodr serve --open
status=$?
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
  stop "  Memodr stopped because something went wrong (the lines above say what)." \
       "  Double-click Start Memodr to try again. If it keeps happening, copy the lines above into" \
       "  a new issue at https://github.com/joelfirenze/memodr/issues"
fi
