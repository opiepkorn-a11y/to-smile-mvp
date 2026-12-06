"""3Shape-Eingangsordner.

Fälle, die aus 3Shape Communicate heruntergeladen werden (ZIP-Export, STL/PLY/OBJ,
Auftragszettel als PDF), werden in den Eingangsordner gelegt. Das Programm prüft den
Ordner regelmäßig und legt je Fall einen **KV-Entwurf** mit den Dateien an:

    Eingang/
      3S-48211.zip                -> KV mit Fallnummer 3S-48211
      3S-48212/                   -> ein Unterordner = ein Fall (Ordnername = Fallnummer)
         oberkiefer.stl
         auftrag.pdf

Verarbeitete Dateien wandern nach `Eingang/verarbeitet/<Datum>/`, nicht lesbare nach
`Eingang/fehler/`. Gibt es schon einen offenen KV mit derselben Fallnummer, werden die
Dateien dort ergänzt. Praxis, Patient und Positionen ergänzt das Labor im KV.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import threading
import time
from pathlib import Path

from .db import db_pfad, protokollieren, transaktion, verbindung
from .kv import ERLAUBTE_ENDUNGEN, datei_hochladen
from .rechnung import Fehler, entwurf_speichern_in

_lock = threading.Lock()
MIN_ALTER_SEKUNDEN = 20  # Dateien, die gerade noch heruntergeladen werden, abwarten


def eingang_ordner() -> Path:
    pfad = os.getenv("ABRECHNUNG_EINGANG")
    ordner = Path(pfad) if pfad else Path(db_pfad()).parent / "3shape-eingang"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


def _fallnummer(name: str) -> str:
    stamm = Path(name).stem if Path(name).suffix else name
    return re.sub(r"[^\w.\-]", "_", stamm).strip("_")[:80] or "ohne-nummer"


def _fertig(pfad: Path, jetzt: float) -> bool:
    """Datei/Ordner wurde seit MIN_ALTER_SEKUNDEN nicht mehr verändert."""
    zeiten = [pfad.stat().st_mtime] + [p.stat().st_mtime for p in pfad.rglob("*")] if pfad.is_dir() \
        else [pfad.stat().st_mtime]
    return jetzt - max(zeiten) >= MIN_ALTER_SEKUNDEN


def _kv_fuer_fall(fall: str) -> tuple[int, bool]:
    z = verbindung().execute(
        "SELECT id FROM rechnungen WHERE dokument = 'kv' AND threeshape_fall = ? "
        "AND kv_status IN ('offen', 'versendet') ORDER BY id DESC LIMIT 1", (fall,)).fetchone()
    if z:
        return z[0], False
    with transaktion() as conn:
        kid = entwurf_speichern_in(conn, {
            "dokument": "kv", "threeshape_fall": fall, "abrechnungsart": "GKV",
            "bemerkung": f"Automatisch aus 3Shape-Eingang übernommen am {dt.date.today().isoformat()} – "
                         "bitte Praxis, Patient und Positionen ergänzen.",
            "positionen": [],
        })
        protokollieren(conn, "3shape_import", f"rechnung:{kid}", f"Fall {fall}")
    return kid, True


def _ablegen(quelle: Path, ziel_basis: Path) -> None:
    ziel = ziel_basis / dt.date.today().isoformat()
    ziel.mkdir(parents=True, exist_ok=True)
    nach = ziel / quelle.name
    i = 1
    while nach.exists():
        nach = ziel / f"{quelle.stem}_{i}{quelle.suffix}"
        i += 1
    shutil.move(str(quelle), str(nach))


def pruefen(jetzt: float | None = None) -> dict:
    """Verarbeitet alle fertigen Einträge im Eingangsordner. Gibt eine Zusammenfassung zurück."""
    jetzt = jetzt or time.time()
    ordner = eingang_ordner()
    ergebnis = {"neue_kv": [], "ergaenzt": [], "fehler": []}
    with _lock:
        for eintrag in sorted(ordner.iterdir()):
            if eintrag.name in ("verarbeitet", "fehler") or eintrag.name.startswith((".", "~")):
                continue
            if eintrag.is_file() and eintrag.suffix.lower() not in ERLAUBTE_ENDUNGEN:
                continue  # z. B. halbe Downloads (.crdownload, .part)
            if not _fertig(eintrag, jetzt):
                continue
            fall = _fallnummer(eintrag.name)
            dateien = [eintrag] if eintrag.is_file() else sorted(
                p for p in eintrag.rglob("*") if p.is_file() and p.suffix.lower() in ERLAUBTE_ENDUNGEN)
            try:
                if not dateien:
                    raise Fehler("keine verwertbaren Dateien")
                kid, neu = _kv_fuer_fall(fall)
                for d in dateien:
                    datei_hochladen(kid, d.name, d.read_bytes())
                (ergebnis["neue_kv"] if neu else ergebnis["ergaenzt"]).append({"fall": fall, "kv_id": kid,
                                                                              "dateien": len(dateien)})
                _ablegen(eintrag, ordner / "verarbeitet")
            except Exception as exc:  # Datei beiseitelegen, nächster Fall
                ergebnis["fehler"].append({"fall": fall, "fehler": str(exc)})
                _ablegen(eintrag, ordner / "fehler")
    return ergebnis


def ueberwachen(intervall: int = 60) -> threading.Thread:
    """Startet die regelmäßige Prüfung im Hintergrund."""
    def schleife():
        while True:
            try:
                e = pruefen()
                if e["neue_kv"] or e["ergaenzt"] or e["fehler"]:
                    print(f"3Shape-Eingang: {e}", flush=True)
            except Exception as exc:
                print(f"3Shape-Eingang: Fehler {exc}", flush=True)
            time.sleep(intervall)
    t = threading.Thread(target=schleife, name="3shape-eingang", daemon=True)
    t.start()
    return t
