#!/bin/bash
# Entfernt den launchd-Dienst der To Smile AuftragsApp (App-Ordner und .env bleiben erhalten).
set -euo pipefail
LABEL="de.tosmile.auftragsapp"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "✓ Dienst entfernt."
