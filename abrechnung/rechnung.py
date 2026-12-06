"""Rechnungslogik: Berechnung, Pflichtangaben-Prüfung, Festschreibung, Storno."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from decimal import ROUND_HALF_UP, Decimal

from .db import protokollieren, transaktion, verbindung

CENT = Decimal("0.01")
ERLAUBTE_MWST = {"0", "7", "19"}


class Fehler(Exception):
    """Fachlicher Fehler, wird als HTTP 400/409 an die Oberfläche gegeben."""


def runden(wert: Decimal) -> Decimal:
    return wert.quantize(CENT, rounding=ROUND_HALF_UP)


def dez(wert) -> Decimal:
    if isinstance(wert, Decimal):
        return wert
    return Decimal(str(wert).replace(",", ".").strip() or "0")


# --------------------------------------------------------------------------- Berechnung

def berechne(positionen: list[dict]) -> dict:
    """Zeilenbeträge kaufmännisch gerundet; USt je Steuersatz auf die Summe
    (entspricht EN 16931 / XRechnung, BR-CO-17)."""
    je_satz: dict[str, Decimal] = {}
    zeilen = []
    for p in positionen:
        betrag = runden(dez(p["menge"]) * dez(p["einzelpreis"]))
        satz = str(p["mwst"])
        je_satz[satz] = je_satz.get(satz, Decimal("0")) + betrag
        zeilen.append(betrag)
    steuern = []
    for satz in sorted(je_satz, key=lambda s: Decimal(s)):
        basis = je_satz[satz]
        steuern.append({
            "satz": satz,
            "basis": basis,
            "steuer": runden(basis * Decimal(satz) / 100),
        })
    netto = sum(je_satz.values(), Decimal("0"))
    mwst = sum((s["steuer"] for s in steuern), Decimal("0"))
    return {
        "zeilen": zeilen,
        "steuern": steuern,
        "netto": runden(netto),
        "mwst": runden(mwst),
        "brutto": runden(netto + mwst),
    }


# --------------------------------------------------------------------------- Prüfung

IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def iban_gueltig(iban: str) -> bool:
    iban = iban.replace(" ", "").upper()
    if not IBAN_RE.match(iban):
        return False
    umgestellt = iban[4:] + iban[:4]
    zahl = "".join(str(int(c, 36)) for c in umgestellt)
    return int(zahl) % 97 == 1


def pruefen(r: dict, labor: dict, praxis: dict | None, positionen: list[dict]) -> tuple[list[str], list[str]]:
    """Prüft Pflichtangaben nach § 14 Abs. 4 UStG, XRechnung (BR-DE) und
    BEL-II-/MDR-Anforderungen. Liefert (fehler, hinweise)."""
    f: list[str] = []
    h: list[str] = []

    # § 14 Abs. 4 Nr. 1 UStG – leistender Unternehmer
    for feld, name in [("name", "Laborname"), ("strasse", "Labor-Straße"),
                       ("plz", "Labor-PLZ"), ("ort", "Labor-Ort")]:
        if not labor.get(feld, "").strip():
            f.append(f"{name} fehlt (Stammdaten Labor, § 14 Abs. 4 Nr. 1 UStG).")
    # § 14 Abs. 4 Nr. 2 UStG
    if not (labor.get("steuernummer", "").strip() or labor.get("ustid", "").strip()):
        f.append("Steuernummer oder USt-IdNr. des Labors fehlt (§ 14 Abs. 4 Nr. 2 UStG).")
    # XRechnung BR-DE-2/5/6/7: Verkäuferkontakt
    if not labor.get("telefon", "").strip():
        f.append("Telefonnummer des Labors fehlt (XRechnung BR-DE-6).")
    if not EMAIL_RE.match(labor.get("email", "").strip()):
        f.append("Gültige E-Mail-Adresse des Labors fehlt (XRechnung BR-DE-7 / BT-34).")
    if not labor.get("inhaber", "").strip():
        f.append("Ansprechpartner/Inhaber des Labors fehlt (XRechnung BR-DE-5).")
    # XRechnung BR-DE-1: Zahlungsanweisungen
    iban = labor.get("iban", "").replace(" ", "")
    if not iban:
        f.append("IBAN des Labors fehlt (XRechnung BR-DE-1).")
    elif not iban_gueltig(iban):
        f.append("IBAN des Labors ist ungültig (Prüfziffer).")

    # Leistungsempfänger
    if not praxis:
        f.append("Keine Praxis (Leistungsempfänger) gewählt.")
    else:
        for feld, name in [("name", "Praxisname"), ("strasse", "Praxis-Straße"),
                           ("plz", "Praxis-PLZ"), ("ort", "Praxis-Ort")]:
            if not praxis.get(feld, "").strip():
                f.append(f"{name} fehlt (§ 14 Abs. 4 Nr. 1 UStG).")
        if not EMAIL_RE.match(praxis.get("email", "").strip()):
            f.append("E-Mail-Adresse der Praxis fehlt – Pflicht als elektronische Adresse in der XRechnung (BT-49).")

    # § 14 Abs. 4 Nr. 6 UStG – Zeitpunkt der Leistung
    if not r.get("leistungsdatum"):
        f.append("Leistungsdatum (Fertigstellung/Lieferung) fehlt (§ 14 Abs. 4 Nr. 6 UStG).")
    else:
        try:
            dt.date.fromisoformat(r["leistungsdatum"])
        except ValueError:
            f.append("Leistungsdatum ist kein gültiges Datum.")

    # § 14 Abs. 4 Nr. 5 UStG – Menge und Art
    if not positionen:
        f.append("Die Rechnung hat keine Positionen.")
    for p in positionen:
        nr = f"Position {p.get('pos', '?')}"
        if not str(p.get("bezeichnung", "")).strip():
            f.append(f"{nr}: Bezeichnung fehlt.")
        if str(p.get("mwst")) not in ERLAUBTE_MWST:
            f.append(f"{nr}: Steuersatz muss 0, 7 oder 19 % sein.")
        if dez(p.get("menge", 0)) == 0:
            f.append(f"{nr}: Menge darf nicht 0 sein.")
        if dez(p.get("einzelpreis", 0)) == 0:
            h.append(f"{nr}: Einzelpreis ist 0,00 € – bitte Preisliste prüfen.")
        if r.get("abrechnungsart") == "GKV" and p.get("art") == "BEB":
            h.append(f"{nr}: BEB-/Privatposition auf Kassenrechnung – nur bei gleich-/andersartiger Versorgung zulässig, bitte getrennt ausweisen.")
        if str(p.get("mwst")) == "0":
            h.append(f"{nr}: 0 % USt – nur mit Befreiungsgrund zulässig (z. B. Kleinunternehmer); bitte steuerlich prüfen.")
        if str(p.get("mwst")) == "19" and p.get("art") in ("BEL", "BEB"):
            h.append(f"{nr}: Zahntechnische Leistungen unterliegen i. d. R. 7 % (§ 12 Abs. 2 Nr. 6 UStG).")

    # BEL II / SGB V
    if r.get("abrechnungsart") == "GKV":
        if not r.get("patient", "").strip():
            f.append("Kassenrechnung: Patientenname fehlt (Zuordnung zum Heil- und Kostenplan).")
        if not any(p.get("art") == "BEL" for p in positionen):
            h.append("Kassenrechnung ohne BEL-II-Position.")
    if not (r.get("herstellungsort", "").strip() and r.get("herstellungsland", "").strip()):
        f.append("Herstellungsort/-land fehlt (Angabepflicht beim Zahnersatz, § 87 Abs. 1a SGB V).")

    # MDR Anhang XIII
    if not json.loads(r.get("materialien") or "[]"):
        h.append("Keine Materialien angegeben – für die Konformitätserklärung (MDR Anhang XIII) und die Rückverfolgbarkeit empfohlen.")
    if not labor.get("prrc", "").strip():
        h.append("Keine verantwortliche Person (PRRC, Art. 15 MDR) in den Labor-Stammdaten.")
    return f, h


# --------------------------------------------------------------------------- Laden

def _row(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None


def labor_laden(conn=None) -> dict:
    conn = conn or verbindung()
    return dict(conn.execute("SELECT * FROM labor WHERE id = 1").fetchone())


def rechnung_laden(rid: int, conn=None) -> dict:
    conn = conn or verbindung()
    r = _row(conn.execute("SELECT * FROM rechnungen WHERE id = ?", (rid,)).fetchone())
    if not r:
        raise Fehler("Rechnung nicht gefunden.")
    r["positionen"] = [dict(p) for p in conn.execute(
        "SELECT * FROM positionen WHERE rechnung_id = ? ORDER BY pos", (rid,))]
    if r["status"] == "entwurf":
        r["labor"] = labor_laden(conn)
        r["praxis"] = _row(conn.execute("SELECT * FROM praxen WHERE id = ?", (r["praxis_id"],)).fetchone()) \
            if r["praxis_id"] else None
    else:
        r["labor"] = json.loads(r["labor_snapshot"])
        r["praxis"] = json.loads(r["praxis_snapshot"])
    r["materialien_liste"] = json.loads(r["materialien"] or "[]")
    summen = berechne(r["positionen"])
    r["steuern"] = [{k: str(v) for k, v in s.items()} for s in summen["steuern"]]
    if r["status"] == "entwurf":
        r["netto"], r["mwst"], r["brutto"] = (str(summen[k]) for k in ("netto", "mwst", "brutto"))
    if r["storno_von"]:
        r["storno_von_nummer"] = conn.execute(
            "SELECT nummer FROM rechnungen WHERE id = ?", (r["storno_von"],)).fetchone()[0]
    return r


# --------------------------------------------------------------------------- Entwurf

ENTWURF_FELDER = ["praxis_id", "abrechnungsart", "patient", "auftragsnummer", "versorgung",
                  "zahnangabe", "leistungsdatum", "herstellungsort", "herstellungsland",
                  "materialien", "bemerkung", "liefertermin", "gueltig_bis", "threeshape_fall"]


def _positionen_normalisieren(roh: list[dict]) -> list[dict]:
    aus = []
    for i, p in enumerate(roh, start=1):
        menge = dez(p.get("menge", 1))
        preis = dez(p.get("einzelpreis", 0))
        if preis < 0:
            raise Fehler(f"Position {i}: negativer Preis – für Gutschriften bitte Storno verwenden.")
        if menge < 0:
            raise Fehler(f"Position {i}: negative Menge – für Gutschriften bitte Storno verwenden.")
        aus.append({
            "pos": i,
            "art": p.get("art", "SONST") if p.get("art") in ("BEL", "BEB", "MAT", "SONST") else "SONST",
            "nummer": str(p.get("nummer", "")).strip(),
            "bezeichnung": str(p.get("bezeichnung", "")).strip(),
            "zahn": str(p.get("zahn", "")).strip(),
            "menge": str(menge.normalize() if menge == menge.to_integral() else menge),
            "einheit": str(p.get("einheit") or "Stück").strip(),
            "einzelpreis": str(runden(preis)),
            "mwst": str(p.get("mwst", "7")),
        })
    return aus


def entwurf_speichern(daten: dict, rid: int | None = None) -> int:
    with transaktion() as conn:
        return entwurf_speichern_in(conn, daten, rid)


def _naechste_kv_nummer(conn, jahr: int) -> str:
    zeile = conn.execute("SELECT letzte FROM kv_nummernkreis WHERE jahr = ?", (jahr,)).fetchone()
    n = (zeile[0] if zeile else 0) + 1
    conn.execute("INSERT INTO kv_nummernkreis (jahr, letzte) VALUES (?, ?) "
                 "ON CONFLICT(jahr) DO UPDATE SET letzte = excluded.letzte", (jahr, n))
    return f"KV-{jahr}-{n:04d}"


def entwurf_speichern_in(conn, daten: dict, rid: int | None = None) -> int:
    positionen = _positionen_normalisieren(daten.get("positionen", []))
    werte = {k: daten.get(k) for k in ENTWURF_FELDER}
    werte["materialien"] = json.dumps(daten.get("materialien") or [], ensure_ascii=False) \
        if not isinstance(daten.get("materialien"), str) else daten["materialien"]
    for k in ENTWURF_FELDER:
        if werte[k] is None:
            werte[k] = "" if k != "praxis_id" else None
    if werte["abrechnungsart"] not in ("GKV", "PRIVAT"):
        werte["abrechnungsart"] = "GKV"
    for k in ("liefertermin", "gueltig_bis", "leistungsdatum"):
        if werte[k]:
            try:
                dt.date.fromisoformat(werte[k])
            except ValueError:
                raise Fehler(f"{k.capitalize()} ist kein gültiges Datum.")
    if True:
        if rid is None:
            labor = labor_laden(conn)
            werte["herstellungsort"] = werte["herstellungsort"] or labor["herstellungsort"]
            werte["herstellungsland"] = werte["herstellungsland"] or labor["herstellungsland"]
            spalten = ", ".join(ENTWURF_FELDER)
            platz = ", ".join("?" for _ in ENTWURF_FELDER)
            cur = conn.execute(f"INSERT INTO rechnungen ({spalten}) VALUES ({platz})",
                               [werte[k] for k in ENTWURF_FELDER])
            rid = cur.lastrowid
            if daten.get("dokument") == "kv":
                conn.execute("UPDATE rechnungen SET dokument = 'kv', kv_status = 'offen', kv_nummer = ? WHERE id = ?",
                             (_naechste_kv_nummer(conn, dt.date.today().year), rid))
                protokollieren(conn, "kv_angelegt", f"rechnung:{rid}")
            else:
                if daten.get("kv_id"):
                    conn.execute("UPDATE rechnungen SET kv_id = ? WHERE id = ?", (daten["kv_id"], rid))
                protokollieren(conn, "entwurf_angelegt", f"rechnung:{rid}")
        else:
            status = conn.execute("SELECT status, dokument, kv_status FROM rechnungen WHERE id = ?", (rid,)).fetchone()
            if not status:
                raise Fehler("Rechnung nicht gefunden.")
            if status[0] != "entwurf":
                raise Fehler("Festgeschriebene Rechnungen können nicht geändert werden – bitte stornieren.")
            if status[1] == "kv" and status[2] in ("freigegeben", "abgelehnt"):
                raise Fehler("Der Kostenvoranschlag ist bereits freigegeben/abgelehnt und kann nicht mehr geändert werden.")
            setz = ", ".join(f"{k} = ?" for k in ENTWURF_FELDER)
            conn.execute(f"UPDATE rechnungen SET {setz} WHERE id = ?",
                         [werte[k] for k in ENTWURF_FELDER] + [rid])
            conn.execute("DELETE FROM positionen WHERE rechnung_id = ?", (rid,))
            protokollieren(conn, "entwurf_geaendert", f"rechnung:{rid}")
        summen = berechne(positionen)
        for p, betrag in zip(positionen, summen["zeilen"]):
            conn.execute(
                "INSERT INTO positionen (rechnung_id, pos, art, nummer, bezeichnung, zahn, menge, "
                "einheit, einzelpreis, mwst, betrag) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (rid, p["pos"], p["art"], p["nummer"], p["bezeichnung"], p["zahn"], p["menge"],
                 p["einheit"], p["einzelpreis"], p["mwst"], str(betrag)))
    return rid


def entwurf_loeschen(rid: int) -> None:
    with transaktion() as conn:
        st = conn.execute("SELECT status FROM rechnungen WHERE id = ?", (rid,)).fetchone()
        if not st:
            raise Fehler("Rechnung nicht gefunden.")
        if st[0] != "entwurf":
            raise Fehler("Festgeschriebene Rechnungen dürfen nicht gelöscht werden (GoBD).")
        if conn.execute("SELECT COUNT(*) FROM rechnungen WHERE kv_id = ?", (rid,)).fetchone()[0]:
            raise Fehler("Zu diesem Kostenvoranschlag gibt es bereits eine Rechnung – er kann nicht gelöscht werden.")
        if conn.execute("SELECT COUNT(*) FROM dateien WHERE rechnung_id = ?", (rid,)).fetchone()[0]:
            raise Fehler("Zu diesem Vorgang sind Dateien hinterlegt – er kann nicht gelöscht werden.")
        if conn.execute("SELECT COUNT(*) FROM auslieferungen WHERE rechnung_id = ?", (rid,)).fetchone()[0]:
            raise Fehler("Zu diesem Entwurf gibt es einen Liefernachweis (Foto) – er kann nicht gelöscht werden.")
        conn.execute("DELETE FROM positionen WHERE rechnung_id = ?", (rid,))
        conn.execute("DELETE FROM rechnungen WHERE id = ?", (rid,))
        protokollieren(conn, "entwurf_geloescht", f"rechnung:{rid}")


# --------------------------------------------------------------------------- Festschreiben

def _naechste_nummer(conn, praefix: str, jahr: int) -> str:
    zeile = conn.execute("SELECT letzte FROM nummernkreis WHERE jahr = ?", (jahr,)).fetchone()
    n = (zeile[0] if zeile else 0) + 1
    conn.execute("INSERT INTO nummernkreis (jahr, letzte) VALUES (?, ?) "
                 "ON CONFLICT(jahr) DO UPDATE SET letzte = excluded.letzte", (jahr, n))
    return f"{praefix or 'RE'}-{jahr}-{n:05d}"


def _hash(r: dict, positionen: list[dict], prev_hash: str) -> str:
    inhalt = {k: r[k] for k in ("nummer", "typ", "rechnungsdatum", "leistungsdatum", "faellig",
                                "patient", "abrechnungsart", "netto", "mwst", "brutto",
                                "labor_snapshot", "praxis_snapshot", "materialien",
                                "herstellungsort", "herstellungsland", "bemerkung")}
    inhalt["positionen"] = [{k: p[k] for k in ("pos", "art", "nummer", "bezeichnung", "zahn", "menge",
                                               "einheit", "einzelpreis", "mwst", "betrag")}
                            for p in positionen]
    inhalt["prev_hash"] = prev_hash
    roh = json.dumps(inhalt, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()


def _letzter_hash(conn) -> str:
    z = conn.execute("SELECT hash FROM rechnungen WHERE hash <> '' "
                     "ORDER BY festgeschrieben_am DESC, id DESC LIMIT 1").fetchone()
    return z[0] if z else ""


def _abschliessen(conn, rid: int, heute: dt.date) -> None:
    r = dict(conn.execute("SELECT * FROM rechnungen WHERE id = ?", (rid,)).fetchone())
    positionen = [dict(p) for p in conn.execute(
        "SELECT * FROM positionen WHERE rechnung_id = ? ORDER BY pos", (rid,))]
    labor = labor_laden(conn)
    summen = berechne(positionen)
    r["nummer"] = _naechste_nummer(conn, labor["rechnungspraefix"], heute.year)
    r["rechnungsdatum"] = heute.isoformat()
    r["faellig"] = (heute + dt.timedelta(days=int(labor["zahlungsziel_tage"] or 0))).isoformat()
    r["netto"], r["mwst"], r["brutto"] = (str(summen[k]) for k in ("netto", "mwst", "brutto"))
    prev = _letzter_hash(conn)
    r["hash"] = _hash(r, positionen, prev)
    conn.execute(
        "UPDATE rechnungen SET status='festgeschrieben', nummer=?, rechnungsdatum=?, faellig=?, "
        "netto=?, mwst=?, brutto=?, labor_snapshot=?, praxis_snapshot=?, prev_hash=?, hash=?, zur_kontrolle=0, "
        "festgeschrieben_am=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
        (r["nummer"], r["rechnungsdatum"], r["faellig"], r["netto"], r["mwst"], r["brutto"],
         r["labor_snapshot"], r["praxis_snapshot"], prev, r["hash"], rid))
    protokollieren(conn, "festgeschrieben", f"rechnung:{rid}", f"{r['nummer']} {r['brutto']} EUR")


def festschreiben(rid: int, heute: dt.date | None = None) -> dict:
    heute = heute or dt.date.today()
    with transaktion() as conn:
        r = rechnung_laden(rid, conn)
        if r["status"] != "entwurf":
            raise Fehler("Rechnung ist bereits festgeschrieben.")
        if r.get("dokument") == "kv":
            raise Fehler("Ein Kostenvoranschlag wird nicht festgeschrieben – nach der Freigabe entsteht daraus eine Rechnung.")
        fehler, _ = pruefen(r, r["labor"], r["praxis"], r["positionen"])
        if fehler:
            raise Fehler("Pflichtangaben fehlen:\n• " + "\n• ".join(fehler))
        # Stammdaten einfrieren, damit spätere Änderungen die Rechnung nicht verändern.
        conn.execute("UPDATE rechnungen SET labor_snapshot = ?, praxis_snapshot = ? WHERE id = ?",
                     (json.dumps(r["labor"], ensure_ascii=False, sort_keys=True),
                      json.dumps(r["praxis"], ensure_ascii=False, sort_keys=True), rid))
        _abschliessen(conn, rid, heute)
    return rechnung_laden(rid)


def stornieren(rid: int, grund: str, heute: dt.date | None = None) -> dict:
    heute = heute or dt.date.today()
    if not grund.strip():
        raise Fehler("Bitte einen Stornogrund angeben.")
    with transaktion() as conn:
        o = dict(conn.execute("SELECT * FROM rechnungen WHERE id = ?", (rid,)).fetchone() or {})
        if not o:
            raise Fehler("Rechnung nicht gefunden.")
        if o["status"] != "festgeschrieben":
            raise Fehler("Nur festgeschriebene, nicht stornierte Rechnungen können storniert werden.")
        if o["typ"] == "384":
            raise Fehler("Eine Stornorechnung kann nicht erneut storniert werden.")
        felder = ["praxis_id", "abrechnungsart", "patient", "auftragsnummer", "versorgung",
                  "zahnangabe", "leistungsdatum", "herstellungsort", "herstellungsland",
                  "materialien", "labor_snapshot", "praxis_snapshot"]
        werte = [o[k] for k in felder]
        bemerkung = f"Storno zu Rechnung {o['nummer']} vom {o['rechnungsdatum']}. Grund: {grund.strip()}"
        cur = conn.execute(
            f"INSERT INTO rechnungen (typ, storno_von, bemerkung, {', '.join(felder)}) "
            f"VALUES ('384', ?, ?, {', '.join('?' for _ in felder)})", [rid, bemerkung] + werte)
        sid = cur.lastrowid
        for p in conn.execute("SELECT * FROM positionen WHERE rechnung_id = ? ORDER BY pos", (rid,)):
            conn.execute(
                "INSERT INTO positionen (rechnung_id, pos, art, nummer, bezeichnung, zahn, menge, "
                "einheit, einzelpreis, mwst, betrag) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sid, p["pos"], p["art"], p["nummer"], p["bezeichnung"], p["zahn"],
                 str(-dez(p["menge"])), p["einheit"], p["einzelpreis"], p["mwst"],
                 str(-dez(p["betrag"]))))
        _abschliessen(conn, sid, heute)
        conn.execute("UPDATE rechnungen SET status = 'storniert', storniert_durch = ? WHERE id = ?",
                     (sid, rid))
        protokollieren(conn, "storniert", f"rechnung:{rid}", f"durch rechnung:{sid}; {grund.strip()}")
    return rechnung_laden(sid)


def kette_pruefen() -> dict:
    """Prüft die Hash-Kette aller festgeschriebenen Rechnungen (Manipulationsnachweis)."""
    conn = verbindung()
    prev = ""
    geprueft = 0
    for z in conn.execute("SELECT id FROM rechnungen WHERE hash <> '' ORDER BY festgeschrieben_am, id"):
        r = dict(conn.execute("SELECT * FROM rechnungen WHERE id = ?", (z[0],)).fetchone())
        pos = [dict(p) for p in conn.execute(
            "SELECT * FROM positionen WHERE rechnung_id = ? ORDER BY pos", (r["id"],))]
        if r["prev_hash"] != prev or _hash(r, pos, prev) != r["hash"]:
            return {"ok": False, "geprueft": geprueft, "fehler_bei": r["nummer"]}
        prev = r["hash"]
        geprueft += 1
    return {"ok": True, "geprueft": geprueft}
