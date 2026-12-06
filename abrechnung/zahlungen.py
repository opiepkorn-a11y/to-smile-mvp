"""Zahlungseingänge, offene Posten und Mahnwesen.

Rechtsgrundlagen (Geschäftsverkehr Labor -> Zahnarztpraxis, beide Unternehmer):
- Verzug: § 286 BGB. Spätestens 30 Tage nach Fälligkeit und Zugang der Rechnung
  (Abs. 3), sonst ab Zugang einer Mahnung nach Fälligkeit (Abs. 1).
- Verzugszinsen: § 288 Abs. 2 BGB, 9 Prozentpunkte über dem Basiszinssatz
  (§ 247 BGB, halbjährlich von der Deutschen Bundesbank veröffentlicht).
- Verzugspauschale: § 288 Abs. 5 BGB, 40 € je Forderung, einmalig.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from .db import protokollieren, transaktion, verbindung
from .rechnung import Fehler, dez, runden

MAHNSTUFEN = {1: "Zahlungserinnerung", 2: "1. Mahnung", 3: "2. und letzte Mahnung"}
PAUSCHALE = Decimal("40.00")
ZINS_AUFSCHLAG = Decimal("9")


def _bezahlt(conn, rid: int) -> Decimal:
    summe = Decimal("0")
    for z in conn.execute("SELECT betrag FROM zahlungen WHERE rechnung_id = ? AND storniert = 0", (rid,)):
        summe += dez(z[0])
    return summe


def _mahnungen(conn, rid: int) -> list[dict]:
    return [dict(m) for m in conn.execute(
        "SELECT * FROM mahnungen WHERE rechnung_id = ? ORDER BY stufe", (rid,))]


def posten(conn, r: dict, heute: dt.date) -> dict:
    """Zahlungsstand einer Rechnung."""
    brutto = dez(r["brutto"])
    bezahlt = _bezahlt(conn, r["id"])
    offen = brutto - bezahlt
    mahn = _mahnungen(conn, r["id"])
    if r["status"] == "storniert" or r["typ"] == "384":
        zustand = "storniert" if r["typ"] == "380" else "storno"
        offen = Decimal("0")
    elif offen <= 0:
        zustand = "bezahlt"
    elif r["faellig"] and dt.date.fromisoformat(r["faellig"]) < heute:
        zustand = "ueberfaellig"
    elif bezahlt > 0:
        zustand = "teilbezahlt"
    else:
        zustand = "offen"
    return {
        "bezahlt": str(runden(bezahlt)),
        "offen": str(runden(offen)),
        "zustand": zustand,
        "mahnstufe": mahn[-1]["stufe"] if mahn else 0,
        "tage_ueberfaellig": max(0, (heute - dt.date.fromisoformat(r["faellig"])).days) if r["faellig"] else 0,
    }


def offene_posten(heute: dt.date | None = None, alle: bool = False) -> list[dict]:
    heute = heute or dt.date.today()
    conn = verbindung()
    aus = []
    for z in conn.execute(
            "SELECT r.*, json_extract(r.praxis_snapshot, '$.name') AS praxis, "
            "json_extract(r.praxis_snapshot, '$.email') AS praxis_email FROM rechnungen r "
            "WHERE r.status <> 'entwurf' AND r.typ = '380' ORDER BY r.faellig, r.nummer"):
        r = dict(z)
        p = posten(conn, r, heute)
        if not alle and p["zustand"] in ("bezahlt", "storniert"):
            continue
        aus.append({k: r[k] for k in ("id", "nummer", "praxis", "praxis_email", "patient", "rechnungsdatum",
                                      "faellig", "brutto")} | p)
    return aus


def zahlungen_der_rechnung(rid: int) -> list[dict]:
    return [dict(z) for z in verbindung().execute(
        "SELECT * FROM zahlungen WHERE rechnung_id = ? ORDER BY datum, id", (rid,))]


def mahnungen_der_rechnung(rid: int) -> list[dict]:
    aus = _mahnungen(verbindung(), rid)
    for m in aus:
        m["bezeichnung"] = MAHNSTUFEN[m["stufe"]]
    return aus


def _rechnung(conn, rid: int) -> dict:
    z = conn.execute("SELECT * FROM rechnungen WHERE id = ?", (rid,)).fetchone()
    if not z:
        raise Fehler("Rechnung nicht gefunden.")
    r = dict(z)
    if r["status"] == "entwurf":
        raise Fehler("Für Entwürfe können keine Zahlungen oder Mahnungen erfasst werden.")
    if r["typ"] != "380":
        raise Fehler("Für Stornorechnungen werden keine Zahlungen oder Mahnungen erfasst.")
    if r["status"] == "storniert":
        raise Fehler("Die Rechnung ist storniert.")
    return r


def zahlung_erfassen(rid: int, datum: str, betrag: str, art: str = "Überweisung", bemerkung: str = "",
                     heute: dt.date | None = None) -> dict:
    heute = heute or dt.date.today()
    try:
        tag = dt.date.fromisoformat(datum)
    except (TypeError, ValueError):
        raise Fehler("Bitte ein gültiges Zahlungsdatum angeben.")
    if tag > heute:
        raise Fehler("Das Zahlungsdatum liegt in der Zukunft.")
    try:
        b = runden(dez(betrag))
    except Exception:
        raise Fehler("Der Betrag ist keine Zahl.")
    if b <= 0:
        raise Fehler("Der Betrag muss größer als 0 sein.")
    with transaktion() as conn:
        r = _rechnung(conn, rid)
        offen = dez(r["brutto"]) - _bezahlt(conn, rid)
        if b > offen:
            raise Fehler(f"Der Betrag ist höher als der offene Betrag ({offen:.2f} €). "
                         "Überzahlungen bitte gesondert klären.")
        cur = conn.execute("INSERT INTO zahlungen (rechnung_id, datum, betrag, art, bemerkung) VALUES (?,?,?,?,?)",
                           (rid, tag.isoformat(), str(b), art.strip() or "Überweisung", bemerkung.strip()))
        protokollieren(conn, "zahlung_erfasst", f"rechnung:{rid}", f"{b} EUR am {tag.isoformat()} (zahlung:{cur.lastrowid})")
        return posten(conn, r, heute)


def zahlung_stornieren(zid: int) -> None:
    with transaktion() as conn:
        z = conn.execute("SELECT * FROM zahlungen WHERE id = ?", (zid,)).fetchone()
        if not z:
            raise Fehler("Zahlung nicht gefunden.")
        if z["storniert"]:
            raise Fehler("Zahlung ist bereits storniert.")
        conn.execute("UPDATE zahlungen SET storniert = 1 WHERE id = ?", (zid,))
        protokollieren(conn, "zahlung_storniert", f"rechnung:{z['rechnung_id']}", f"zahlung:{zid} {z['betrag']} EUR")


def verzugsbeginn(r: dict, erste_mahnung: str | None) -> dt.date:
    """Frühester sicherer Verzugsbeginn: Zugang der ersten Mahnung nach Fälligkeit
    oder 30 Tage nach Fälligkeit (§ 286 Abs. 1 und 3 BGB)."""
    kandidaten = [dt.date.fromisoformat(r["faellig"]) + dt.timedelta(days=30)]
    if erste_mahnung:
        kandidaten.append(dt.date.fromisoformat(erste_mahnung) + dt.timedelta(days=1))
    return min(kandidaten)


def mahnung_vorschau(rid: int, heute: dt.date | None = None, pauschale: bool = False,
                     zinsen: bool = False) -> dict:
    heute = heute or dt.date.today()
    conn = verbindung()
    r = _rechnung(conn, rid)
    labor = dict(conn.execute("SELECT * FROM labor WHERE id = 1").fetchone())
    p = posten(conn, r, heute)
    if p["zustand"] != "ueberfaellig":
        raise Fehler("Gemahnt werden können nur überfällige, nicht vollständig bezahlte Rechnungen.")
    mahn = _mahnungen(conn, rid)
    stufe = (mahn[-1]["stufe"] if mahn else 0) + 1
    if stufe > 3:
        raise Fehler("Die letzte Mahnstufe ist erreicht – bitte gerichtliches Mahnverfahren oder Inkasso prüfen.")
    if mahn and dt.date.fromisoformat(mahn[-1]["frist"]) >= heute:
        raise Fehler(f"Die Frist der letzten Mahnung läuft noch bis {mahn[-1]['frist']}.")
    offen = dez(p["offen"])
    gebuehr = runden(dez(labor.get("mahngebuehr") or "0")) if stufe >= 2 else Decimal("0.00")
    pausch = Decimal("0.00")
    hinweise = []
    if pauschale:
        if stufe < 2:
            hinweise.append("Die Verzugspauschale wird erst ab der 1. Mahnung (nach Eintritt des Verzugs) berechnet.")
        elif any(dez(m["pauschale"]) > 0 for m in mahn):
            hinweise.append("Die Verzugspauschale wurde bereits geltend gemacht (nur einmal je Forderung).")
        else:
            pausch = PAUSCHALE
    zins = Decimal("0.00")
    zinssatz = ""
    if zinsen:
        basis = (labor.get("basiszinssatz") or "").strip()
        if not basis:
            hinweise.append("Für Verzugszinsen bitte den aktuellen Basiszinssatz in den Labor-Stammdaten eintragen.")
        elif stufe < 2:
            hinweise.append("Verzugszinsen werden erst ab der 1. Mahnung berechnet.")
        else:
            satz = dez(basis) + ZINS_AUFSCHLAG
            beginn = verzugsbeginn(r, mahn[0]["datum"] if mahn else None)
            tage = max(0, (heute - beginn).days)
            zins = runden(offen * satz / 100 * tage / 365)
            zinssatz = f"{satz} % p. a. ab {beginn.isoformat()} ({tage} Tage)"
    # Gebühren und Pauschale früherer Mahnungen bleiben geschuldet.
    frueher = runden(sum((dez(m["gebuehr"]) + dez(m["pauschale"]) for m in mahn), Decimal("0")))
    frist = heute + dt.timedelta(days=int(labor.get("mahnfrist_tage") or 10))
    return {
        "rechnung_id": rid, "stufe": stufe, "bezeichnung": MAHNSTUFEN[stufe], "datum": heute.isoformat(),
        "frist": frist.isoformat(), "offen": str(runden(offen)), "gebuehr": str(gebuehr),
        "pauschale": str(pausch), "zinsen": str(zins), "zinssatz": zinssatz, "fruehere_kosten": str(frueher),
        "gesamt": str(runden(offen + gebuehr + pausch + zins + frueher)), "hinweise": hinweise,
    }


def mahnung_erstellen(rid: int, heute: dt.date | None = None, pauschale: bool = False,
                      zinsen: bool = False) -> dict:
    v = mahnung_vorschau(rid, heute, pauschale, zinsen)
    with transaktion() as conn:
        cur = conn.execute(
            "INSERT INTO mahnungen (rechnung_id, stufe, datum, frist, offen, gebuehr, pauschale, zinsen, zinssatz, "
            "fruehere_kosten) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rid, v["stufe"], v["datum"], v["frist"], v["offen"], v["gebuehr"], v["pauschale"], v["zinsen"],
             v["zinssatz"], v["fruehere_kosten"]))
        protokollieren(conn, "mahnung_erstellt", f"rechnung:{rid}", f"{v['bezeichnung']} über {v['gesamt']} EUR")
    v["id"] = cur.lastrowid
    return v


def mahnung_laden(mid: int) -> dict:
    z = verbindung().execute("SELECT * FROM mahnungen WHERE id = ?", (mid,)).fetchone()
    if not z:
        raise Fehler("Mahnung nicht gefunden.")
    m = dict(z)
    m["bezeichnung"] = MAHNSTUFEN[m["stufe"]]
    m["gesamt"] = str(runden(dez(m["offen"]) + dez(m["gebuehr"]) + dez(m["pauschale"]) + dez(m["zinsen"])
                             + dez(m["fruehere_kosten"])))
    return m
