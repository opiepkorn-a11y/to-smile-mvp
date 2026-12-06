"""Liefernachweis: Fotos der Auslieferung, aufgenommen mit dem Handy.

Die Fotos werden als Dateien neben der Datenbank abgelegt (Ordner `fotos/`),
benannt nach ihrer SHA-256-Prüfsumme. Die Datenbank speichert nur Metadaten
und die Prüfsumme; Einträge sind unveränderlich (Trigger), Fotos werden nie
gelöscht. Das Handy verkleinert die Bilder vor dem Hochladen und entfernt
dabei Standort- und Kameradaten (EXIF).
"""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
from pathlib import Path

from .db import db_pfad, protokollieren, transaktion, verbindung
from .rechnung import Fehler

MAX_BYTES = 8 * 1024 * 1024
TYPEN = {b"\xff\xd8\xff": ("image/jpeg", ".jpg"), b"\x89PNG\r\n\x1a\n": ("image/png", ".png")}


def foto_ordner() -> Path:
    pfad = db_pfad()
    basis = Path("/tmp") if pfad == ":memory:" else Path(pfad).parent
    ordner = basis / "fotos"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


def _typ(daten: bytes) -> tuple[str, str]:
    for magie, typ in TYPEN.items():
        if daten.startswith(magie):
            return typ
    raise Fehler("Das Foto muss ein JPEG- oder PNG-Bild sein.")


def erfassen(rid: int, foto_base64: str, empfaenger: str = "", bemerkung: str = "", erfasst_von: str = "") -> dict:
    roh = foto_base64.split(",", 1)[1] if foto_base64.startswith("data:") else foto_base64
    try:
        daten = base64.b64decode(roh, validate=True)
    except (binascii.Error, ValueError):
        raise Fehler("Das Foto konnte nicht gelesen werden.")
    if not daten:
        raise Fehler("Es wurde kein Foto übertragen.")
    if len(daten) > MAX_BYTES:
        raise Fehler("Das Foto ist zu groß (max. 8 MB).")
    mime, endung = _typ(daten)
    pruefsumme = hashlib.sha256(daten).hexdigest()
    datei = f"{pruefsumme}{endung}"
    with transaktion() as conn:
        r = conn.execute("SELECT id, status, typ, dokument FROM rechnungen WHERE id = ?", (rid,)).fetchone()
        if not r:
            raise Fehler("Rechnung nicht gefunden.")
        if r["dokument"] == "kv":
            raise Fehler("Für einen Kostenvoranschlag kann keine Auslieferung erfasst werden – bitte erst freigeben.")
        if r["typ"] == "384" or r["status"] == "storniert":
            raise Fehler("Für stornierte Rechnungen kann keine Auslieferung erfasst werden.")
        ziel = foto_ordner() / datei
        if not ziel.exists():
            tmp = ziel.with_suffix(".tmp")
            tmp.write_bytes(daten)
            tmp.rename(ziel)
        cur = conn.execute(
            "INSERT INTO auslieferungen (rechnung_id, empfaenger, bemerkung, datei, mime, groesse, sha256, erfasst_von) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (rid, empfaenger.strip()[:200], bemerkung.strip()[:1000], datei, mime, len(daten), pruefsumme,
             erfasst_von[:100]))
        if r["status"] == "entwurf":
            # Lieferdatum = Leistungsdatum (§ 14 Abs. 4 Nr. 6 UStG); Rechnung liegt danach zur Kontrolle bereit.
            heute = dt.date.today().isoformat()
            conn.execute("UPDATE rechnungen SET leistungsdatum = ?, zur_kontrolle = 1 WHERE id = ?", (heute, rid))
        protokollieren(conn, "auslieferung_erfasst", f"rechnung:{rid}",
                       f"foto sha256:{pruefsumme[:16]}… an {empfaenger.strip()[:80]}")
    return laden(cur.lastrowid)


def laden(aid: int) -> dict:
    z = verbindung().execute("SELECT * FROM auslieferungen WHERE id = ?", (aid,)).fetchone()
    if not z:
        raise Fehler("Auslieferung nicht gefunden.")
    return dict(z)


def der_rechnung(rid: int) -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT * FROM auslieferungen WHERE rechnung_id = ? ORDER BY zeit, id", (rid,))]


def foto(aid: int) -> tuple[bytes, str]:
    a = laden(aid)
    pfad = foto_ordner() / a["datei"]
    if not pfad.exists():
        raise Fehler("Die Fotodatei fehlt – bitte aus der Datensicherung wiederherstellen.")
    daten = pfad.read_bytes()
    if hashlib.sha256(daten).hexdigest() != a["sha256"]:
        raise Fehler("Die Fotodatei wurde verändert (Prüfsumme stimmt nicht).")
    return daten, a["mime"]


def auswahl(suche: str = "", limit: int = 40) -> list[dict]:
    """Rechnungen/Entwürfe für die Handy-App, neueste zuerst."""
    sql = ("SELECT r.id, r.status, r.nummer, r.patient, r.auftragsnummer, r.versorgung, r.leistungsdatum, "
           "r.liefertermin, r.zahnangabe, r.threeshape_fall, "
           "COALESCE(json_extract(NULLIF(r.praxis_snapshot,''), '$.name'), p.name) AS praxis, "
           "COALESCE(json_extract(NULLIF(r.praxis_snapshot,''), '$.ort'), p.ort) AS ort, "
           "(SELECT COUNT(*) FROM auslieferungen a WHERE a.rechnung_id = r.id) AS fotos, "
           "(SELECT MAX(zeit) FROM auslieferungen a WHERE a.rechnung_id = r.id) AS geliefert_am "
           "FROM rechnungen r LEFT JOIN praxen p ON p.id = r.praxis_id "
           "WHERE r.typ = '380' AND r.status <> 'storniert' AND r.dokument = 'rechnung'")
    args: list = []
    if suche.strip():
        sql += (" AND (LOWER(COALESCE(r.nummer,'')) LIKE ? OR LOWER(r.patient) LIKE ? OR LOWER(r.auftragsnummer) LIKE ? "
                "OR LOWER(COALESCE(json_extract(NULLIF(r.praxis_snapshot,''), '$.name'), p.name, '')) LIKE ?)")
        args += [f"%{suche.strip().lower()}%"] * 4
    sql += (" ORDER BY (fotos > 0), CASE WHEN r.liefertermin = '' THEN 1 ELSE 0 END, r.liefertermin, "
            "geliefert_am DESC, r.id DESC LIMIT ?")
    args.append(min(limit, 200))
    return [dict(z) for z in verbindung().execute(sql, args)]
