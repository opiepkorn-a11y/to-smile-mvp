"""Automatische Datensicherung der Abrechnungsdatenbank.

Nutzt die Online-Backup-Funktion von SQLite: Die Sicherung ist auch dann
konsistent, wenn gerade gearbeitet wird. Jede Sicherung wird nach dem
Schreiben mit `PRAGMA integrity_check` geprüft.

Aufruf:
    python -m abrechnung.backup --ziel /backup                 # einmalig
    python -m abrechnung.backup --ziel /backup --taeglich 02:30  # dauerhaft, täglich

Ältere Sicherungen werden nach --behalten Tagen gelöscht (Standard 400),
mindestens die letzten 14 bleiben immer erhalten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sqlite3
import sys
import time
from pathlib import Path

from .db import db_pfad

PRAEFIX = "abrechnung-"


def sichern(ziel: Path, quelle: str | None = None, jetzt: dt.datetime | None = None) -> Path:
    quelle = quelle or db_pfad()
    if not Path(quelle).exists():
        raise FileNotFoundError(f"Datenbank nicht gefunden: {quelle}")
    jetzt = jetzt or dt.datetime.now()
    ziel.mkdir(parents=True, exist_ok=True)
    datei = ziel / f"{PRAEFIX}{jetzt:%Y-%m-%d_%H%M%S}.db"
    tmp = datei.with_suffix(".tmp")
    src = sqlite3.connect(f"file:{quelle}?mode=ro", uri=True)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
        ergebnis = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if ergebnis != "ok":
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Sicherung fehlerhaft: {ergebnis}")
    tmp.rename(datei)
    return datei


def fotos_sichern(ziel: Path, quelle: Path | None = None, ordner: str = "fotos") -> int:
    """Kopiert neue Lieferfotos bzw. Fall-Dateien nach ziel/<ordner>. Die Dateien sind
    unveränderlich und nach ihrer Prüfsumme benannt – vorhandene werden übersprungen."""
    quelle = quelle or Path(db_pfad()).parent / ordner
    if not quelle.is_dir():
        return 0
    zielordner = ziel / ordner
    zielordner.mkdir(parents=True, exist_ok=True)
    neu = 0
    for f in quelle.iterdir():
        if f.suffix == ".tmp" or not f.is_file() or (zielordner / f.name).exists():
            continue
        daten = f.read_bytes()
        if hashlib.sha256(daten).hexdigest() != f.stem:
            print(f"WARNUNG: Foto {f.name} hat eine falsche Prüfsumme und wird nicht gesichert.", file=sys.stderr)
            continue
        tmp = zielordner / (f.name + ".tmp")
        tmp.write_bytes(daten)
        tmp.rename(zielordner / f.name)
        neu += 1
    return neu


def aufraeumen(ziel: Path, behalten_tage: int, mindestens: int = 14, heute: dt.date | None = None) -> list[Path]:
    heute = heute or dt.date.today()
    dateien = sorted(ziel.glob(f"{PRAEFIX}*.db"))
    geloescht = []
    for d in dateien[:-mindestens] if mindestens else dateien:
        try:
            tag = dt.datetime.strptime(d.stem[len(PRAEFIX):len(PRAEFIX) + 10], "%Y-%m-%d").date()
        except ValueError:
            continue
        if (heute - tag).days > behalten_tage:
            d.unlink()
            geloescht.append(d)
    return geloescht


def _naechster_lauf(uhrzeit: dt.time, jetzt: dt.datetime) -> dt.datetime:
    lauf = jetzt.replace(hour=uhrzeit.hour, minute=uhrzeit.minute, second=0, microsecond=0)
    return lauf if lauf > jetzt else lauf + dt.timedelta(days=1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Datensicherung der Abrechnung")
    ap.add_argument("--ziel", required=True, type=Path)
    ap.add_argument("--behalten", type=int, default=400, help="Tage, die Sicherungen aufbewahrt werden")
    ap.add_argument("--taeglich", help="Uhrzeit HH:MM für die tägliche Sicherung (läuft dauerhaft)")
    a = ap.parse_args(argv)

    def lauf():
        try:
            datei = sichern(a.ziel)
            fotos = fotos_sichern(a.ziel) + fotos_sichern(a.ziel, ordner="dateien")
            weg = aufraeumen(a.ziel, a.behalten)
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} Sicherung OK: {datei.name}, {fotos} neue Fotos/Dateien"
                  + (f", {len(weg)} alte gelöscht" if weg else ""), flush=True)
            return True
        except Exception as exc:
            print(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} SICHERUNG FEHLGESCHLAGEN: {exc}", file=sys.stderr, flush=True)
            return False

    if not a.taeglich:
        return 0 if lauf() else 1
    uhrzeit = dt.time.fromisoformat(a.taeglich)
    print(f"Tägliche Sicherung um {a.taeglich} nach {a.ziel}", flush=True)
    # Beim ersten Start legt die Anwendung die Datenbank erst an – kurz warten.
    for _ in range(60):
        if Path(db_pfad()).exists():
            break
        time.sleep(5)
    lauf()  # direkt beim Start einmal sichern
    while True:
        naechster = _naechster_lauf(uhrzeit, dt.datetime.now())
        time.sleep(max(1, (naechster - dt.datetime.now()).total_seconds()))
        lauf()


if __name__ == "__main__":
    sys.exit(main())
