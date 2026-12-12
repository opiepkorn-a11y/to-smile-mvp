#!/bin/bash
# Richtet die To Smile AuftragsApp als Dienst auf dem Mac mini ein.
# Aufruf (im App-Ordner, OHNE sudo):  ./macos/install.sh
# Kann gefahrlos mehrfach ausgeführt werden (z. B. nach einem Update).
set -euo pipefail

LABEL="de.tosmile.auftragsapp"
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$HOME/Library/Logs/to-smile"
PLIST_ZIEL="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "$(uname)" != "Darwin" ]; then
    echo "Dieses Skript ist für macOS gedacht." >&2
    exit 1
fi
if [ "$(id -u)" = "0" ]; then
    echo "Bitte NICHT mit sudo ausführen, sondern als normaler Benutzer." >&2
    exit 1
fi

# launchd darf ohne Sonderfreigabe nicht auf Schreibtisch/Dokumente/Downloads zugreifen.
case "$APP_DIR" in
    "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
        echo "Fehler: Der App-Ordner liegt in $APP_DIR." >&2
        echo "Bitte nach $HOME/to-smile-mvp verschieben (macOS blockiert dort sonst den Dienst)." >&2
        exit 1 ;;
esac

echo "→ App-Ordner: $APP_DIR"

# 1. Python prüfen
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    echo "Fehler: Python 3.9 oder neuer wird benötigt (python.org oder 'brew install python')." >&2
    exit 1
fi
echo "→ Python: $(python3 --version)"

# 2. Virtuelle Umgebung + Abhängigkeiten
if [ ! -d "$APP_DIR/.venv" ]; then
    echo "→ Lege virtuelle Umgebung an …"
    python3 -m venv "$APP_DIR/.venv"
fi
echo "→ Installiere Abhängigkeiten …"
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

# 3. Konfiguration
if [ ! -f "$APP_DIR/.env" ]; then
    cp "$APP_DIR/macos/env.example" "$APP_DIR/.env"
    echo "→ .env angelegt – bitte RESEND_API_KEY und HINWEIS_ABSENDER eintragen:"
    echo "     open -e \"$APP_DIR/.env\""
fi
chmod 600 "$APP_DIR/.env"

# 4. launchd-Datei schreiben
mkdir -p "$LOG_DIR" "$HOME/Library/LaunchAgents"
chmod +x "$APP_DIR/macos/start.sh"
sed -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__LOG_DIR__#$LOG_DIR#g" \
    "$APP_DIR/macos/$LABEL.plist" > "$PLIST_ZIEL"
plutil -lint "$PLIST_ZIEL" >/dev/null

# 5. Dienst (neu) laden und starten
DOMAIN="gui/$(id -u)"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST_ZIEL"
launchctl enable "$DOMAIN/$LABEL"
launchctl kickstart -k "$DOMAIN/$LABEL"

PORT="$(grep -E '^PORT=' "$APP_DIR/.env" | cut -d= -f2 || true)"
PORT="${PORT:-8000}"
sleep 3
if curl -fsS "http://127.0.0.1:$PORT/api/status" >/dev/null 2>&1; then
    echo "✓ Die AuftragsApp läuft: http://$(scutil --get LocalHostName 2>/dev/null || echo localhost).local:$PORT"
else
    echo "⚠ Dienst installiert, antwortet aber noch nicht. Protokoll ansehen:"
    echo "     tail -n 50 \"$LOG_DIR/auftragsapp-fehler.log\""
fi
