#!/bin/bash
# Starts one part of the app at login (see `make autostart`): ollama, backend or frontend.
# When that part already runs, for example in a terminal, this waits and takes over once it has ended.
set -u
cd "$(dirname "$0")/.." || exit 1
export PATH="$PWD/.venv/bin:$HOME/.local/bin:$HOME/.local/node/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG=en_US.UTF-8

case "${1:-}" in
  ollama) port=11434 ;;
  backend) port=8000 ;;
  frontend) port=3000 ;;
  *) echo "usage: $0 ollama|backend|frontend"; exit 2 ;;
esac
say() { echo "$(date '+%F %T') $*"; }
listening() { nc -z 127.0.0.1 "$1" >/dev/null 2>&1; }

# The scheduler needs the Mac awake. The screen may still go dark. Ends together with this script.
[ "$1" = backend ] && caffeinate -i -w $$ &

free=0
listening "$port" && say "$1 already runs elsewhere; waiting to take over"
while [ "$free" -lt 3 ]; do  # three times in a row: a restart after a code change is not the end
  if listening "$port"; then free=0; else free=$((free + 1)); fi
  sleep 3
done

if [ "$1" = backend ]; then
  until listening 5533; do say "waiting for the database"; sleep 5; done
  sleep 3
fi
say "starting $1"
exec make "$1"
