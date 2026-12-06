#!/bin/sh
# Startet als root, übergibt die Datenordner an den Benutzer "labor" und
# läuft dann ohne Root-Rechte weiter (wichtig auf der Synology, wo neue
# Ordner meist root gehören).
set -e
if [ "$(id -u)" = "0" ]; then
    for d in /data /backup; do
        if [ -d "$d" ] && [ -w "$d" ]; then chown -R labor:labor "$d"; fi
    done
    exec setpriv --reuid=labor --regid=labor --init-groups "$@"
fi
exec "$@"
