"""SQLite-Speicher für die Abrechnung.

Festgeschriebene Rechnungen sind per Datenbank-Trigger gegen Änderung und
Löschung geschützt (GoBD: Unveränderbarkeit). Korrekturen laufen ausschließlich
über Stornorechnungen.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

_lock = threading.RLock()

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS labor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT '',
    inhaber TEXT NOT NULL DEFAULT '',
    strasse TEXT NOT NULL DEFAULT '',
    plz TEXT NOT NULL DEFAULT '',
    ort TEXT NOT NULL DEFAULT '',
    land TEXT NOT NULL DEFAULT 'DE',
    telefon TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    steuernummer TEXT NOT NULL DEFAULT '',
    ustid TEXT NOT NULL DEFAULT '',
    handelsregister TEXT NOT NULL DEFAULT '',
    iban TEXT NOT NULL DEFAULT '',
    bic TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '',
    zahlungsziel_tage INTEGER NOT NULL DEFAULT 30,
    herstellungsort TEXT NOT NULL DEFAULT '',
    herstellungsland TEXT NOT NULL DEFAULT 'DE',
    prrc TEXT NOT NULL DEFAULT '',
    rechnungspraefix TEXT NOT NULL DEFAULT 'RE'
);
INSERT OR IGNORE INTO labor (id) VALUES (1);

CREATE TABLE IF NOT EXISTS praxen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    zahnarzt TEXT NOT NULL DEFAULT '',
    strasse TEXT NOT NULL DEFAULT '',
    plz TEXT NOT NULL DEFAULT '',
    ort TEXT NOT NULL DEFAULT '',
    land TEXT NOT NULL DEFAULT 'DE',
    email TEXT NOT NULL DEFAULT '',
    ustid TEXT NOT NULL DEFAULT '',
    kundennummer TEXT NOT NULL DEFAULT '',
    aktiv INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS leistungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    art TEXT NOT NULL CHECK (art IN ('BEL', 'BEB', 'MAT', 'SONST')),
    nummer TEXT NOT NULL,
    bezeichnung TEXT NOT NULL,
    einheit TEXT NOT NULL DEFAULT 'Stück',
    preis TEXT NOT NULL DEFAULT '0.00',
    mwst TEXT NOT NULL DEFAULT '7',
    aktiv INTEGER NOT NULL DEFAULT 1,
    UNIQUE (art, nummer)
);

CREATE TABLE IF NOT EXISTS rechnungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL DEFAULT 'entwurf'
        CHECK (status IN ('entwurf', 'festgeschrieben', 'storniert')),
    typ TEXT NOT NULL DEFAULT '380',
    nummer TEXT UNIQUE,
    storno_von INTEGER REFERENCES rechnungen(id),
    storniert_durch INTEGER REFERENCES rechnungen(id),
    praxis_id INTEGER REFERENCES praxen(id),
    abrechnungsart TEXT NOT NULL DEFAULT 'GKV' CHECK (abrechnungsart IN ('GKV', 'PRIVAT')),
    patient TEXT NOT NULL DEFAULT '',
    auftragsnummer TEXT NOT NULL DEFAULT '',
    versorgung TEXT NOT NULL DEFAULT '',
    zahnangabe TEXT NOT NULL DEFAULT '',
    leistungsdatum TEXT NOT NULL DEFAULT '',
    rechnungsdatum TEXT NOT NULL DEFAULT '',
    faellig TEXT NOT NULL DEFAULT '',
    herstellungsort TEXT NOT NULL DEFAULT '',
    herstellungsland TEXT NOT NULL DEFAULT 'DE',
    materialien TEXT NOT NULL DEFAULT '[]',
    bemerkung TEXT NOT NULL DEFAULT '',
    labor_snapshot TEXT NOT NULL DEFAULT '',
    praxis_snapshot TEXT NOT NULL DEFAULT '',
    netto TEXT NOT NULL DEFAULT '0.00',
    mwst TEXT NOT NULL DEFAULT '0.00',
    brutto TEXT NOT NULL DEFAULT '0.00',
    prev_hash TEXT NOT NULL DEFAULT '',
    hash TEXT NOT NULL DEFAULT '',
    erstellt_am TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    festgeschrieben_am TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS positionen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    pos INTEGER NOT NULL,
    art TEXT NOT NULL,
    nummer TEXT NOT NULL DEFAULT '',
    bezeichnung TEXT NOT NULL,
    zahn TEXT NOT NULL DEFAULT '',
    menge TEXT NOT NULL,
    einheit TEXT NOT NULL DEFAULT 'Stück',
    einzelpreis TEXT NOT NULL,
    mwst TEXT NOT NULL,
    betrag TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nummernkreis (
    jahr INTEGER PRIMARY KEY,
    letzte INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS zahlungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    datum TEXT NOT NULL,
    betrag TEXT NOT NULL,
    art TEXT NOT NULL DEFAULT 'Überweisung',
    bemerkung TEXT NOT NULL DEFAULT '',
    erfasst_am TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    storniert INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mahnungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    stufe INTEGER NOT NULL,
    datum TEXT NOT NULL,
    frist TEXT NOT NULL,
    offen TEXT NOT NULL,
    gebuehr TEXT NOT NULL DEFAULT '0.00',
    pauschale TEXT NOT NULL DEFAULT '0.00',
    zinsen TEXT NOT NULL DEFAULT '0.00',
    zinssatz TEXT NOT NULL DEFAULT '',
    fruehere_kosten TEXT NOT NULL DEFAULT '0.00',
    erstellt_am TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS versand (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    art TEXT NOT NULL DEFAULT 'rechnung',
    empfaenger TEXT NOT NULL,
    zeit TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    ergebnis TEXT NOT NULL DEFAULT ''
);

-- Zahlungen und Mahnungen werden nie gelöscht oder geändert; eine falsch
-- erfasste Zahlung wird als storniert markiert (nur 0 -> 1 erlaubt).
CREATE TRIGGER IF NOT EXISTS zahlung_unveraenderlich
BEFORE UPDATE ON zahlungen
WHEN NOT (OLD.storniert = 0 AND NEW.storniert = 1 AND NEW.betrag = OLD.betrag
          AND NEW.datum = OLD.datum AND NEW.rechnung_id = OLD.rechnung_id)
BEGIN
    SELECT RAISE(ABORT, 'Zahlungen sind unveränderlich – bitte stornieren und neu erfassen.');
END;

CREATE TRIGGER IF NOT EXISTS zahlung_nicht_loeschbar
BEFORE DELETE ON zahlungen
BEGIN
    SELECT RAISE(ABORT, 'Zahlungen dürfen nicht gelöscht werden.');
END;

CREATE TRIGGER IF NOT EXISTS mahnung_unveraenderlich
BEFORE UPDATE ON mahnungen
BEGIN
    SELECT RAISE(ABORT, 'Mahnungen sind unveränderlich.');
END;

CREATE TRIGGER IF NOT EXISTS mahnung_nicht_loeschbar
BEFORE DELETE ON mahnungen
BEGIN
    SELECT RAISE(ABORT, 'Mahnungen dürfen nicht gelöscht werden.');
END;

CREATE TABLE IF NOT EXISTS auslieferungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    zeit TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    empfaenger TEXT NOT NULL DEFAULT '',
    bemerkung TEXT NOT NULL DEFAULT '',
    datei TEXT NOT NULL,
    mime TEXT NOT NULL,
    groesse INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    erfasst_von TEXT NOT NULL DEFAULT ''
);

CREATE TRIGGER IF NOT EXISTS auslieferung_unveraenderlich
BEFORE UPDATE ON auslieferungen
BEGIN
    SELECT RAISE(ABORT, 'Liefernachweise sind unveränderlich.');
END;

CREATE TRIGGER IF NOT EXISTS auslieferung_nicht_loeschbar
BEFORE DELETE ON auslieferungen
BEGIN
    SELECT RAISE(ABORT, 'Liefernachweise dürfen nicht gelöscht werden.');
END;

CREATE TABLE IF NOT EXISTS kv_nummernkreis (
    jahr INTEGER PRIMARY KEY,
    letzte INTEGER NOT NULL
);

-- Dateien zum Fall (z. B. 3Shape-Export: STL/PLY/ZIP, Auftragszettel als PDF)
CREATE TABLE IF NOT EXISTS dateien (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
    name TEXT NOT NULL,
    mime TEXT NOT NULL,
    groesse INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    zeit TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TRIGGER IF NOT EXISTS datei_unveraenderlich
BEFORE UPDATE ON dateien
BEGIN
    SELECT RAISE(ABORT, 'Dateien sind unveränderlich.');
END;

CREATE TABLE IF NOT EXISTS protokoll (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    aktion TEXT NOT NULL,
    objekt TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT ''
);

-- GoBD: festgeschriebene Rechnungen sind unveränderlich. Erlaubt ist nur der
-- Statuswechsel festgeschrieben -> storniert mit Verweis auf die Stornorechnung.
CREATE TRIGGER IF NOT EXISTS rechnung_unveraenderlich
BEFORE UPDATE ON rechnungen
WHEN OLD.status <> 'entwurf' AND NOT (
    OLD.status = 'festgeschrieben' AND NEW.status = 'storniert'
    AND OLD.storniert_durch IS NULL AND NEW.storniert_durch IS NOT NULL
    AND NEW.nummer IS OLD.nummer AND NEW.brutto = OLD.brutto
    AND NEW.netto = OLD.netto AND NEW.mwst = OLD.mwst AND NEW.hash = OLD.hash
    AND NEW.prev_hash = OLD.prev_hash AND NEW.rechnungsdatum = OLD.rechnungsdatum
    AND NEW.patient = OLD.patient AND NEW.praxis_snapshot = OLD.praxis_snapshot
    AND NEW.labor_snapshot = OLD.labor_snapshot AND NEW.materialien = OLD.materialien
    AND NEW.leistungsdatum = OLD.leistungsdatum AND NEW.bemerkung = OLD.bemerkung
)
BEGIN
    SELECT RAISE(ABORT, 'Festgeschriebene Rechnung ist unveränderlich (GoBD). Bitte stornieren.');
END;

CREATE TRIGGER IF NOT EXISTS rechnung_nicht_loeschbar
BEFORE DELETE ON rechnungen
WHEN OLD.status <> 'entwurf'
BEGIN
    SELECT RAISE(ABORT, 'Festgeschriebene Rechnung darf nicht gelöscht werden (GoBD).');
END;

CREATE TRIGGER IF NOT EXISTS position_unveraenderlich
BEFORE UPDATE ON positionen
WHEN (SELECT status FROM rechnungen WHERE id = OLD.rechnung_id) <> 'entwurf'
BEGIN
    SELECT RAISE(ABORT, 'Positionen festgeschriebener Rechnungen sind unveränderlich.');
END;

CREATE TRIGGER IF NOT EXISTS position_nicht_loeschbar
BEFORE DELETE ON positionen
WHEN (SELECT status FROM rechnungen WHERE id = OLD.rechnung_id) <> 'entwurf'
BEGIN
    SELECT RAISE(ABORT, 'Positionen festgeschriebener Rechnungen sind unveränderlich.');
END;

CREATE TRIGGER IF NOT EXISTS position_nicht_nachtragen
BEFORE INSERT ON positionen
WHEN (SELECT status FROM rechnungen WHERE id = NEW.rechnung_id) <> 'entwurf'
BEGIN
    SELECT RAISE(ABORT, 'Festgeschriebene Rechnung kann nicht ergänzt werden.');
END;

CREATE TRIGGER IF NOT EXISTS protokoll_unveraenderlich
BEFORE UPDATE ON protokoll
BEGIN
    SELECT RAISE(ABORT, 'Protokoll ist unveränderlich.');
END;

CREATE TRIGGER IF NOT EXISTS protokoll_nicht_loeschbar
BEFORE DELETE ON protokoll
BEGIN
    SELECT RAISE(ABORT, 'Protokoll ist unveränderlich.');
END;
"""


def db_pfad() -> str:
    pfad = os.getenv("ABRECHNUNG_DB")
    if pfad:
        return pfad
    if os.getenv("VERCEL"):
        # Serverless: nur /tmp ist beschreibbar und NICHT dauerhaft.
        return "/tmp/abrechnung.db"
    return str(Path(__file__).resolve().parent.parent / "data" / "abrechnung.db")


def speicher_dauerhaft() -> bool:
    if os.getenv("ABRECHNUNG_DB"):
        return os.getenv("ABRECHNUNG_DB") != ":memory:"
    return not os.getenv("VERCEL")


_conn: sqlite3.Connection | None = None
_conn_pfad: str | None = None


def verbindung() -> sqlite3.Connection:
    global _conn, _conn_pfad
    pfad = db_pfad()
    with _lock:
        if _conn is None or _conn_pfad != pfad:
            if pfad != ":memory:":
                Path(pfad).parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(pfad, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.executescript(SCHEMA)
            _migrieren(_conn)
            _conn_pfad = pfad
            from .katalog import beispielkatalog_einspielen

            beispielkatalog_einspielen(_conn)
        return _conn


# Spalten, die nach der ersten Version hinzugekommen sind (bestehende Datenbanken
# werden beim Start ergänzt).
NACHTRAEGLICHE_SPALTEN = {
    "rechnungen": {
        # 'rechnung' oder 'kv' (Kostenvoranschlag). KVs werden nie festgeschrieben.
        "dokument": "TEXT NOT NULL DEFAULT 'rechnung'",
        "kv_nummer": "TEXT NOT NULL DEFAULT ''",
        "kv_status": "TEXT NOT NULL DEFAULT ''",
        "kv_freigabe_am": "TEXT NOT NULL DEFAULT ''",
        "kv_freigabe_durch": "TEXT NOT NULL DEFAULT ''",
        "kv_id": "INTEGER",
        "liefertermin": "TEXT NOT NULL DEFAULT ''",
        "gueltig_bis": "TEXT NOT NULL DEFAULT ''",
        "threeshape_fall": "TEXT NOT NULL DEFAULT ''",
        "zur_kontrolle": "INTEGER NOT NULL DEFAULT 0",
    },
    "labor": {
        "mahnfrist_tage": "INTEGER NOT NULL DEFAULT 10",
        "mahngebuehr": "TEXT NOT NULL DEFAULT '0.00'",
        "basiszinssatz": "TEXT NOT NULL DEFAULT ''",
    },
}


def _migrieren(conn: sqlite3.Connection) -> None:
    for tabelle, spalten in NACHTRAEGLICHE_SPALTEN.items():
        vorhanden = {z[1] for z in conn.execute(f"PRAGMA table_info({tabelle})")}
        for name, typ in spalten.items():
            if name not in vorhanden:
                conn.execute(f"ALTER TABLE {tabelle} ADD COLUMN {name} {typ}")


@contextmanager
def transaktion():
    conn = verbindung()
    with _lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def protokollieren(conn: sqlite3.Connection, aktion: str, objekt: str, details: str = "") -> None:
    conn.execute(
        "INSERT INTO protokoll (aktion, objekt, details) VALUES (?, ?, ?)",
        (aktion, objekt, details),
    )


def zuruecksetzen_fuer_tests() -> None:
    global _conn, _conn_pfad
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        _conn_pfad = None
