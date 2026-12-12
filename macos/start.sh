#!/bin/bash
# Startet die To Smile AuftragsApp mit uvicorn.
# Wird von launchd aufgerufen (siehe de.tosmile.auftragsapp.plist),
# kann aber auch von Hand gestartet werden: ./macos/start.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"

# Zugangsdaten und Einstellungen laden (RESEND_API_KEY, HINWEIS_ABSENDER, HOST, PORT)
if [ -f "$APP_DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$APP_DIR/.env"
    set +a
else
    echo "$(date '+%F %T') Hinweis: keine .env gefunden – Mailversand bleibt deaktiviert."
fi

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"

if [ ! -x "$APP_DIR/.venv/bin/uvicorn" ]; then
    echo "$(date '+%F %T') Fehler: .venv fehlt. Bitte zuerst ./macos/install.sh ausführen." >&2
    exit 1
fi

echo "$(date '+%F %T') Starte To Smile AuftragsApp auf $HOST:$PORT"
exec "$APP_DIR/.venv/bin/uvicorn" main:app --host "$HOST" --port "$PORT" --proxy-headers
