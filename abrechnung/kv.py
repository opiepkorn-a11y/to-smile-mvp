"""Kostenvoranschlag (KV) und Fall-Dateien.

Ablauf:
1. KV anlegen (Positionen wie bei der Rechnung), drucken oder per E-Mail an die Praxis.
2. Die Praxis gibt frei (Antwort per E-Mail/Telefon/Unterschrift) -> „Freigabe erfasst“.
   Dabei entsteht automatisch ein Rechnungsentwurf mit allen Positionen und dem Liefertermin.
3. Bei der Auslieferung (Foto in der Handy-App) wird der Entwurf auf das Lieferdatum gesetzt
   und als „zur Kontrolle“ markiert.
4. Im Labor: kurz prüfen -> „Festschreiben & senden“ (ein Klick).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import mimetypes
import re
from pathlib import Path

from .db import db_pfad, protokollieren, transaktion, verbindung
from .rechnung import Fehler, entwurf_speichern_in, rechnung_laden

MAX_DATEI = 200 * 1024 * 1024
ERLAUBTE_ENDUNGEN = {".stl", ".ply", ".obj", ".zip", ".pdf", ".jpg", ".jpeg", ".png", ".xml", ".dcm", ".3oxz"}


def _kv(conn, kid: int) -> dict:
    z = conn.execute("SELECT * FROM rechnungen WHERE id = ?", (kid,)).fetchone()
    if not z or z["dokument"] != "kv":
        raise Fehler("Kostenvoranschlag nicht gefunden.")
    return dict(z)


def als_versendet_markieren(conn, kid: int) -> None:
    conn.execute("UPDATE rechnungen SET kv_status = 'versendet' WHERE id = ? AND kv_status = 'offen'", (kid,))


def freigeben(kid: int, durch: str, datum: str = "") -> dict:
    """Erfasst die Freigabe der Praxis und legt den Rechnungsentwurf an."""
    datum = datum or dt.date.today().isoformat()
    try:
        dt.date.fromisoformat(datum)
    except ValueError:
        raise Fehler("Freigabedatum ist ungültig.")
    if not durch.strip():
        raise Fehler("Bitte angeben, wer freigegeben hat (z. B. „Dr. Beispiel per E-Mail“).")
    with transaktion() as conn:
        k = _kv(conn, kid)
        if k["kv_status"] in ("freigegeben", "abgelehnt"):
            raise Fehler("Dieser Kostenvoranschlag ist bereits abgeschlossen.")
        r = rechnung_laden(kid, conn)
        if not r["positionen"]:
            raise Fehler("Der Kostenvoranschlag hat keine Positionen.")
        conn.execute("UPDATE rechnungen SET kv_status = 'freigegeben', kv_freigabe_am = ?, kv_freigabe_durch = ? "
                     "WHERE id = ?", (datum, durch.strip()[:200], kid))
        daten = {k2: r[k2] for k2 in ("praxis_id", "abrechnungsart", "patient", "auftragsnummer", "versorgung",
                                      "zahnangabe", "herstellungsort", "herstellungsland", "materialien",
                                      "liefertermin", "threeshape_fall")}
        daten["bemerkung"] = f"Gemäß Kostenvoranschlag {r['kv_nummer']}, freigegeben am {datum}."
        daten["leistungsdatum"] = ""
        daten["positionen"] = r["positionen"]
        daten["kv_id"] = kid
        rid = entwurf_speichern_in(conn, daten)
        # Fall-Dateien (3Shape) auch an der Rechnung sichtbar machen
        conn.execute("INSERT INTO dateien (rechnung_id, name, mime, groesse, sha256, zeit) "
                     "SELECT ?, name, mime, groesse, sha256, zeit FROM dateien WHERE rechnung_id = ?", (rid, kid))
        protokollieren(conn, "kv_freigegeben", f"rechnung:{kid}", f"durch {durch.strip()[:80]}, Rechnungsentwurf {rid}")
    return {"kv_id": kid, "rechnung_id": rid}


def ablehnen(kid: int, grund: str) -> None:
    with transaktion() as conn:
        k = _kv(conn, kid)
        if k["kv_status"] in ("freigegeben", "abgelehnt"):
            raise Fehler("Dieser Kostenvoranschlag ist bereits abgeschlossen.")
        conn.execute("UPDATE rechnungen SET kv_status = 'abgelehnt', kv_freigabe_am = ?, kv_freigabe_durch = ? "
                     "WHERE id = ?", (dt.date.today().isoformat(), ("Abgelehnt: " + grund.strip())[:200], kid))
        protokollieren(conn, "kv_abgelehnt", f"rechnung:{kid}", grund.strip()[:200])


def liste() -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT r.id, r.kv_nummer, r.kv_status, r.patient, r.auftragsnummer, r.versorgung, r.liefertermin, "
        "r.kv_freigabe_am, r.threeshape_fall, p.name AS praxis, "
        "(SELECT x.id FROM rechnungen x WHERE x.kv_id = r.id ORDER BY x.id LIMIT 1) AS rechnung_id "
        "FROM rechnungen r LEFT JOIN praxen p ON p.id = r.praxis_id WHERE r.dokument = 'kv' ORDER BY r.id DESC")]


def zur_kontrolle() -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT r.id, r.patient, r.auftragsnummer, r.leistungsdatum, r.liefertermin, p.name AS praxis, "
        "(SELECT MAX(zeit) FROM auslieferungen a WHERE a.rechnung_id = r.id) AS geliefert_am "
        "FROM rechnungen r LEFT JOIN praxen p ON p.id = r.praxis_id "
        "WHERE r.dokument = 'rechnung' AND r.status = 'entwurf' AND r.zur_kontrolle = 1 ORDER BY r.leistungsdatum")]


# ------------------------------------------------------------------ Dateien (3Shape-Export u. a.)

def datei_ordner() -> Path:
    ordner = Path(db_pfad()).parent / "dateien"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


def datei_hochladen(rid: int, name: str, inhalt: bytes) -> dict:
    name = re.sub(r"[^\w.\- ]", "_", Path(name or "").name).strip() or "datei"
    endung = Path(name).suffix.lower()
    if endung not in ERLAUBTE_ENDUNGEN:
        raise Fehler(f"Dateityp {endung or '(ohne Endung)'} nicht erlaubt. Erlaubt: "
                     + ", ".join(sorted(ERLAUBTE_ENDUNGEN)))
    if not inhalt:
        raise Fehler("Die Datei ist leer.")
    if len(inhalt) > MAX_DATEI:
        raise Fehler("Die Datei ist zu groß (max. 200 MB).")
    pruef = hashlib.sha256(inhalt).hexdigest()
    with transaktion() as conn:
        if not conn.execute("SELECT 1 FROM rechnungen WHERE id = ?", (rid,)).fetchone():
            raise Fehler("Vorgang nicht gefunden.")
        ziel = datei_ordner() / pruef
        if not ziel.exists():
            tmp = ziel.with_suffix(".tmp")
            tmp.write_bytes(inhalt)
            tmp.rename(ziel)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        cur = conn.execute("INSERT INTO dateien (rechnung_id, name, mime, groesse, sha256) VALUES (?,?,?,?,?)",
                           (rid, name, mime, len(inhalt), pruef))
        protokollieren(conn, "datei_hochgeladen", f"rechnung:{rid}", f"{name} ({len(inhalt)} Bytes)")
    return dict(verbindung().execute("SELECT * FROM dateien WHERE id = ?", (cur.lastrowid,)).fetchone())


def dateien(rid: int) -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT * FROM dateien WHERE rechnung_id = ? ORDER BY id", (rid,))]


def datei_lesen(did: int) -> tuple[dict, bytes]:
    z = verbindung().execute("SELECT * FROM dateien WHERE id = ?", (did,)).fetchone()
    if not z:
        raise Fehler("Datei nicht gefunden.")
    d = dict(z)
    pfad = datei_ordner() / d["sha256"]
    if not pfad.exists():
        raise Fehler("Die Datei fehlt – bitte aus der Datensicherung wiederherstellen.")
    inhalt = pfad.read_bytes()
    if hashlib.sha256(inhalt).hexdigest() != d["sha256"]:
        raise Fehler("Die Datei wurde verändert (Prüfsumme stimmt nicht).")
    return d, inhalt
