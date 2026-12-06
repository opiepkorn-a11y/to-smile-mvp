"""Leistungskatalog (BEL II / BEB / Material).

WICHTIG: Die BEL-II-Höchstpreise werden je KZV-Bereich zwischen den
Landesinnungen und den Krankenkassen-Landesverbänden vereinbart und gelten
für gewerbliche Labore und Praxislabore unterschiedlich. Sie dürfen deshalb
nicht pauschal ausgeliefert werden. Die Beispielpositionen werden mit Preis
0,00 € angelegt und müssen vor der ersten Rechnung mit der gültigen
Preisliste der eigenen Region gepflegt oder per CSV-Import ersetzt werden.
"""
from __future__ import annotations

import csv
import io
import sqlite3
from decimal import Decimal, InvalidOperation

BEISPIELE = [
    # art, nummer, bezeichnung, einheit, mwst
    ("BEL", "001 0", "Modell", "Stück", "7"),
    ("BEL", "002 1", "Doublieren eines Modells", "Stück", "7"),
    ("BEL", "012 0", "Mittelwertartikulator", "Stück", "7"),
    ("BEL", "933 0", "Versandkosten", "Stück", "7"),
    ("BEL", "970 0", "Verarbeitungsaufwand NEM-Legierung", "Stück", "7"),
    ("BEB", "P-ZRK", "Vollanatomische Zirkonoxidkrone (Privatleistung)", "Stück", "7"),
    ("BEB", "P-SCH", "Aufbissschiene, tiefgezogen (Privatleistung)", "Stück", "7"),
    ("MAT", "M-EM", "Edelmetalllegierung (lt. Materialnachweis)", "g", "7"),
    ("MAT", "M-ZR", "Zirkonoxid-Rohling anteilig", "Stück", "7"),
]


def beispielkatalog_einspielen(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM leistungen").fetchone()[0]:
        return
    conn.executemany(
        "INSERT INTO leistungen (art, nummer, bezeichnung, einheit, preis, mwst) "
        "VALUES (?, ?, ?, ?, '0.00', ?)",
        BEISPIELE,
    )


def _dezimal(wert: str, feld: str, zeile: int) -> str:
    try:
        d = Decimal(wert.strip().replace("€", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"Zeile {zeile}: ungültiger Wert für {feld}: {wert!r}")
    if d < 0:
        raise ValueError(f"Zeile {zeile}: {feld} darf nicht negativ sein")
    return str(d.quantize(Decimal("0.01")))


def csv_importieren(conn: sqlite3.Connection, inhalt: str) -> int:
    """Importiert/aktualisiert Leistungen aus CSV (Trenner ; oder ,).

    Spalten: art;nummer;bezeichnung;einheit;preis;mwst
    """
    inhalt = inhalt.lstrip("﻿")
    dialekt = csv.Sniffer().sniff(inhalt.splitlines()[0], delimiters=";,")
    leser = csv.DictReader(io.StringIO(inhalt), dialect=dialekt)
    pflicht = {"art", "nummer", "bezeichnung", "preis"}
    spalten = {s.strip().lower() for s in (leser.fieldnames or [])}
    if not pflicht <= spalten:
        raise ValueError(f"CSV braucht die Spalten {', '.join(sorted(pflicht))} (optional: einheit, mwst)")
    anzahl = 0
    for i, roh in enumerate(leser, start=2):
        z = {k.strip().lower(): (v or "").strip() for k, v in roh.items() if k}
        art = z["art"].upper()
        if art not in ("BEL", "BEB", "MAT", "SONST"):
            raise ValueError(f"Zeile {i}: art muss BEL, BEB, MAT oder SONST sein")
        if not z["nummer"] or not z["bezeichnung"]:
            raise ValueError(f"Zeile {i}: nummer und bezeichnung sind Pflicht")
        mwst = z.get("mwst") or "7"
        if mwst not in ("0", "7", "19"):
            raise ValueError(f"Zeile {i}: mwst muss 0, 7 oder 19 sein")
        conn.execute(
            "INSERT INTO leistungen (art, nummer, bezeichnung, einheit, preis, mwst) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(art, nummer) DO UPDATE SET "
            "bezeichnung=excluded.bezeichnung, einheit=excluded.einheit, "
            "preis=excluded.preis, mwst=excluded.mwst, aktiv=1",
            (art, z["nummer"], z["bezeichnung"], z.get("einheit") or "Stück",
             _dezimal(z["preis"], "preis", i), mwst),
        )
        anzahl += 1
    return anzahl
