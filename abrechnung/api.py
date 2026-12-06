"""HTTP-Schnittstelle der Abrechnung (FastAPI-Router)."""
from __future__ import annotations

import csv
import io
import json
import os
import secrets
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from . import auslieferung, druck, kv, laborxml, mail, rechnung, xrechnung, zahlungen
from .db import protokollieren, speicher_dauerhaft, transaktion, verbindung
from .katalog import csv_importieren

_basic = HTTPBasic(auto_error=False)


def zugang(cred: Optional[HTTPBasicCredentials] = Depends(_basic)):
    """Passwortschutz (HTTP Basic). Aktiv, sobald ABRECHNUNG_PASSWORT gesetzt ist."""
    passwort = os.getenv("ABRECHNUNG_PASSWORT")
    if not passwort:
        return
    benutzer = os.getenv("ABRECHNUNG_BENUTZER", "labor")
    if cred is None or not (secrets.compare_digest(cred.username.encode(), benutzer.encode())
                            and secrets.compare_digest(cred.password.encode(), passwort.encode())):
        raise HTTPException(401, "Anmeldung erforderlich", headers={"WWW-Authenticate": 'Basic realm="Abrechnung"'})


router = APIRouter(dependencies=[Depends(zugang)])

LABOR_FELDER = ["name", "inhaber", "strasse", "plz", "ort", "land", "telefon", "email", "steuernummer",
                "ustid", "handelsregister", "iban", "bic", "bank", "zahlungsziel_tage", "herstellungsort",
                "herstellungsland", "prrc", "rechnungspraefix", "mahnfrist_tage", "mahngebuehr", "basiszinssatz"]
PRAXIS_FELDER = ["name", "zahnarzt", "strasse", "plz", "ort", "land", "email", "ustid", "kundennummer"]


def _fehler(exc: Exception):
    if isinstance(exc, rechnung.Fehler):
        raise HTTPException(400, str(exc))
    raise exc


class Praxis(BaseModel):
    name: str = Field(min_length=1)
    zahnarzt: str = ""
    strasse: str = ""
    plz: str = ""
    ort: str = ""
    land: str = "DE"
    email: str = ""
    ustid: str = ""
    kundennummer: str = ""


class Leistung(BaseModel):
    art: str
    nummer: str = Field(min_length=1)
    bezeichnung: str = Field(min_length=1)
    einheit: str = "Stück"
    preis: str = "0.00"
    mwst: str = "7"
    aktiv: bool = True


class Position(BaseModel):
    art: str = "BEL"
    nummer: str = ""
    bezeichnung: str = ""
    zahn: str = ""
    menge: str = "1"
    einheit: str = "Stück"
    einzelpreis: str = "0.00"
    mwst: str = "7"


class Material(BaseModel):
    bezeichnung: str = ""
    hersteller: str = ""
    charge: str = ""
    ce: str = ""
    menge: str = ""


class Entwurf(BaseModel):
    dokument: str = "rechnung"
    liefertermin: str = ""
    gueltig_bis: str = ""
    threeshape_fall: str = ""
    praxis_id: Optional[int] = None
    abrechnungsart: str = "GKV"
    patient: str = ""
    auftragsnummer: str = ""
    versorgung: str = ""
    zahnangabe: str = ""
    leistungsdatum: str = ""
    herstellungsort: str = ""
    herstellungsland: str = ""
    materialien: list[Material] = []
    bemerkung: str = ""
    positionen: list[Position] = []


# ------------------------------------------------------------------ Oberfläche

@router.get("/abrechnung", response_class=HTMLResponse)
def oberflaeche():
    return HTMLResponse((Path(__file__).parent / "oberflaeche.html").read_text(encoding="utf-8"))


@router.get("/api/abrechnung/status")
def status():
    return {"speicher_dauerhaft": speicher_dauerhaft(), "kette": rechnung.kette_pruefen(),
            "passwortschutz": bool(os.getenv("ABRECHNUNG_PASSWORT")), "mail_bereit": mail.bereit()}


# ------------------------------------------------------------------ Labor

@router.get("/api/abrechnung/labor")
def labor_lesen():
    return rechnung.labor_laden()


@router.put("/api/abrechnung/labor")
def labor_speichern(daten: dict = Body(...)):
    werte = {k: daten[k] for k in LABOR_FELDER if k in daten}
    if "zahlungsziel_tage" in werte:
        try:
            werte["zahlungsziel_tage"] = max(0, int(werte["zahlungsziel_tage"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "Zahlungsziel muss eine Zahl sein.")
    if "mahnfrist_tage" in werte:
        try:
            werte["mahnfrist_tage"] = max(1, int(werte["mahnfrist_tage"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "Mahnfrist muss eine Zahl sein.")
    for feld, name in (("mahngebuehr", "Mahngebühr"), ("basiszinssatz", "Basiszinssatz")):
        if feld in werte and str(werte[feld]).strip():
            try:
                wert = rechnung.dez(werte[feld])
            except Exception:
                raise HTTPException(400, f"{name} ist keine Zahl.")
            if feld == "mahngebuehr" and wert < 0:
                raise HTTPException(400, "Mahngebühr darf nicht negativ sein.")
            werte[feld] = str(rechnung.runden(wert)) if feld == "mahngebuehr" else str(wert)
    werte = {k: (v.strip() if isinstance(v, str) else v) for k, v in werte.items()}
    if werte.get("iban") and not rechnung.iban_gueltig(werte["iban"]):
        raise HTTPException(400, "Die IBAN ist ungültig (Prüfziffer).")
    if not werte:
        return rechnung.labor_laden()
    with transaktion() as conn:
        conn.execute(f"UPDATE labor SET {', '.join(f'{k} = ?' for k in werte)} WHERE id = 1",
                     list(werte.values()))
        protokollieren(conn, "stammdaten_geaendert", "labor", ", ".join(werte))
    return rechnung.labor_laden()


# ------------------------------------------------------------------ Praxen

@router.get("/api/abrechnung/praxen")
def praxen():
    return [dict(z) for z in verbindung().execute("SELECT * FROM praxen WHERE aktiv = 1 ORDER BY name")]


@router.post("/api/abrechnung/praxen")
def praxis_anlegen(p: Praxis):
    with transaktion() as conn:
        cur = conn.execute(f"INSERT INTO praxen ({', '.join(PRAXIS_FELDER)}) VALUES "
                           f"({', '.join('?' for _ in PRAXIS_FELDER)})",
                           [getattr(p, k).strip() for k in PRAXIS_FELDER])
        protokollieren(conn, "praxis_angelegt", f"praxis:{cur.lastrowid}")
    return {"id": cur.lastrowid}


@router.put("/api/abrechnung/praxen/{pid}")
def praxis_aendern(pid: int, p: Praxis):
    with transaktion() as conn:
        conn.execute(f"UPDATE praxen SET {', '.join(f'{k} = ?' for k in PRAXIS_FELDER)} WHERE id = ?",
                     [getattr(p, k).strip() for k in PRAXIS_FELDER] + [pid])
        protokollieren(conn, "praxis_geaendert", f"praxis:{pid}")
    return {"id": pid}


@router.delete("/api/abrechnung/praxen/{pid}")
def praxis_archivieren(pid: int):
    # Nur deaktivieren: festgeschriebene Rechnungen verweisen auf die Praxis.
    with transaktion() as conn:
        conn.execute("UPDATE praxen SET aktiv = 0 WHERE id = ?", (pid,))
        protokollieren(conn, "praxis_archiviert", f"praxis:{pid}")
    return {"ok": True}


# ------------------------------------------------------------------ Leistungskatalog

@router.get("/api/abrechnung/leistungen")
def leistungen():
    return [dict(z) for z in verbindung().execute(
        "SELECT * FROM leistungen WHERE aktiv = 1 ORDER BY art, nummer")]


def _leistung_werte(l: Leistung):
    if l.art not in ("BEL", "BEB", "MAT", "SONST"):
        raise HTTPException(400, "Art muss BEL, BEB, MAT oder SONST sein.")
    if l.mwst not in rechnung.ERLAUBTE_MWST:
        raise HTTPException(400, "Steuersatz muss 0, 7 oder 19 sein.")
    try:
        preis = rechnung.runden(rechnung.dez(l.preis))
    except Exception:
        raise HTTPException(400, "Preis ist keine Zahl.")
    if preis < 0:
        raise HTTPException(400, "Preis darf nicht negativ sein.")
    return [l.art, l.nummer.strip(), l.bezeichnung.strip(), l.einheit.strip() or "Stück", str(preis), l.mwst]


@router.post("/api/abrechnung/leistungen")
def leistung_anlegen(l: Leistung):
    werte = _leistung_werte(l)
    with transaktion() as conn:
        try:
            cur = conn.execute("INSERT INTO leistungen (art, nummer, bezeichnung, einheit, preis, mwst) "
                               "VALUES (?,?,?,?,?,?)", werte)
        except Exception:
            raise HTTPException(400, "Diese Leistungsnummer existiert bereits.")
        protokollieren(conn, "leistung_angelegt", f"leistung:{cur.lastrowid}", " ".join(werte[:2]))
    return {"id": cur.lastrowid}


@router.put("/api/abrechnung/leistungen/{lid}")
def leistung_aendern(lid: int, l: Leistung):
    werte = _leistung_werte(l)
    with transaktion() as conn:
        try:
            conn.execute("UPDATE leistungen SET art=?, nummer=?, bezeichnung=?, einheit=?, preis=?, mwst=?, "
                         "aktiv=? WHERE id=?", werte + [int(l.aktiv), lid])
        except Exception:
            raise HTTPException(400, "Diese Leistungsnummer existiert bereits.")
        protokollieren(conn, "leistung_geaendert", f"leistung:{lid}", f"{werte[1]} Preis {werte[4]}")
    return {"id": lid}


@router.post("/api/abrechnung/leistungen/import")
def leistungen_import(inhalt: str = Body(..., media_type="text/plain")):
    try:
        with transaktion() as conn:
            n = csv_importieren(conn, inhalt)
            protokollieren(conn, "katalog_import", "leistungen", f"{n} Zeilen")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"importiert": n}


# ------------------------------------------------------------------ Rechnungen

@router.get("/api/abrechnung/rechnungen")
def rechnungen():
    return [dict(z) for z in verbindung().execute(
        "SELECT r.id, r.status, r.typ, r.nummer, r.abrechnungsart, r.patient, r.auftragsnummer, "
        "r.rechnungsdatum, r.leistungsdatum, r.faellig, r.brutto, r.storno_von, r.storniert_durch, "
        "COALESCE(json_extract(NULLIF(r.praxis_snapshot,''), '$.name'), p.name) AS praxis, "
        "(SELECT COUNT(*) FROM auslieferungen a WHERE a.rechnung_id = r.id) AS fotos "
        "FROM rechnungen r LEFT JOIN praxen p ON p.id = r.praxis_id WHERE r.dokument = 'rechnung' "
        "ORDER BY r.id DESC")]


@router.get("/api/abrechnung/rechnungen/{rid}")
def rechnung_lesen(rid: int):
    try:
        r = rechnung.rechnung_laden(rid)
    except Exception as exc:
        _fehler(exc)
    if r["status"] == "entwurf":
        r["fehler"], r["hinweise"] = rechnung.pruefen(r, r["labor"], r["praxis"], r["positionen"])
    return r


@router.post("/api/abrechnung/rechnungen")
def rechnung_anlegen(e: Entwurf):
    try:
        rid = rechnung.entwurf_speichern(e.model_dump())
    except Exception as exc:
        _fehler(exc)
    return rechnung_lesen(rid)


@router.put("/api/abrechnung/rechnungen/{rid}")
def rechnung_aendern(rid: int, e: Entwurf):
    try:
        rechnung.entwurf_speichern(e.model_dump(), rid)
    except Exception as exc:
        _fehler(exc)
    return rechnung_lesen(rid)


@router.delete("/api/abrechnung/rechnungen/{rid}")
def rechnung_loeschen(rid: int):
    try:
        rechnung.entwurf_loeschen(rid)
    except Exception as exc:
        _fehler(exc)
    return {"ok": True}


@router.post("/api/abrechnung/rechnungen/{rid}/festschreiben")
def rechnung_festschreiben(rid: int):
    try:
        return rechnung.festschreiben(rid)
    except Exception as exc:
        _fehler(exc)


@router.post("/api/abrechnung/rechnungen/{rid}/storno")
def rechnung_stornieren(rid: int, daten: dict = Body(...)):
    try:
        return rechnung.stornieren(rid, str(daten.get("grund", "")))
    except Exception as exc:
        _fehler(exc)


def _festgeschrieben(rid: int) -> dict:
    try:
        r = rechnung.rechnung_laden(rid)
    except Exception as exc:
        _fehler(exc)
    if r["status"] == "entwurf":
        raise HTTPException(400, "XML wird erst nach dem Festschreiben erzeugt.")
    return r


@router.get("/api/abrechnung/rechnungen/{rid}/xrechnung.xml")
def rechnung_xrechnung(rid: int):
    r = _festgeschrieben(rid)
    return Response(xrechnung.erzeuge(r), media_type="application/xml", headers={
        "Content-Disposition": f'attachment; filename="XRechnung_{r["nummer"]}.xml"'})


@router.get("/api/abrechnung/rechnungen/{rid}/labor.xml")
def rechnung_laborxml(rid: int):
    r = _festgeschrieben(rid)
    return Response(laborxml.erzeuge(r), media_type="application/xml", headers={
        "Content-Disposition": f'attachment; filename="Laborrechnung_{r["nummer"]}.xml"'})


@router.get("/api/abrechnung/rechnungen/{rid}/druck", response_class=HTMLResponse)
def rechnung_druck(rid: int, erklaerung: bool = True):
    try:
        r = rechnung.rechnung_laden(rid)
    except Exception as exc:
        _fehler(exc)
    return HTMLResponse(druck.dokument(r, erklaerung))


# ------------------------------------------------------------------ Export (GoBD Datenzugriff)

@router.get("/api/abrechnung/export/rechnungen.csv")
def export_csv(jahr: Optional[int] = None):
    conn = verbindung()
    sql = ("SELECT r.*, p.pos, p.art AS pos_art, p.nummer AS pos_nummer, p.bezeichnung, p.zahn, p.menge, "
           "p.einheit, p.einzelpreis, p.mwst AS pos_mwst, p.betrag FROM rechnungen r "
           "JOIN positionen p ON p.rechnung_id = r.id WHERE r.status <> 'entwurf'")
    args: list = []
    if jahr:
        sql += " AND substr(r.rechnungsdatum, 1, 4) = ?"
        args.append(str(jahr))
    sql += " ORDER BY r.nummer, p.pos"
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")
    spalten = ["nummer", "typ", "status", "rechnungsdatum", "leistungsdatum", "faellig", "abrechnungsart",
               "praxis", "patient", "auftragsnummer", "netto", "mwst", "brutto", "pos", "pos_art", "pos_nummer",
               "bezeichnung", "zahn", "menge", "einheit", "einzelpreis", "pos_mwst", "betrag", "hash"]
    w.writerow(spalten)
    for z in conn.execute(sql, args):
        d = dict(z)
        d["praxis"] = json.loads(d["praxis_snapshot"] or "{}").get("name", "")
        w.writerow([d.get(s, "") for s in spalten])
    return Response("﻿" + puffer.getvalue(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="rechnungsausgang{"_" + str(jahr) if jahr else ""}.csv"'})


@router.get("/api/abrechnung/protokoll")
def protokoll(limit: int = 200):
    return [dict(z) for z in verbindung().execute(
        "SELECT * FROM protokoll ORDER BY id DESC LIMIT ?", (min(limit, 2000),))]


# ------------------------------------------------------------------ Zahlungen & Mahnungen

def _fach(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except rechnung.Fehler as exc:
        raise HTTPException(400, str(exc))


@router.get("/api/abrechnung/offene-posten")
def offene_posten(alle: bool = False):
    return zahlungen.offene_posten(alle=alle)


@router.get("/api/abrechnung/rechnungen/{rid}/konto")
def konto(rid: int):
    r = _fach(rechnung.rechnung_laden, rid)
    if r["status"] == "entwurf":
        return {"posten": None, "zahlungen": [], "mahnungen": [], "versand": []}
    import datetime as dt
    return {
        "posten": zahlungen.posten(verbindung(), r, dt.date.today()),
        "zahlungen": zahlungen.zahlungen_der_rechnung(rid),
        "mahnungen": zahlungen.mahnungen_der_rechnung(rid),
        "versand": [dict(z) for z in verbindung().execute(
            "SELECT * FROM versand WHERE rechnung_id = ? ORDER BY id DESC", (rid,))],
    }


class Zahlung(BaseModel):
    datum: str
    betrag: str
    art: str = "Überweisung"
    bemerkung: str = ""


@router.post("/api/abrechnung/rechnungen/{rid}/zahlungen")
def zahlung_erfassen(rid: int, z: Zahlung):
    return _fach(zahlungen.zahlung_erfassen, rid, z.datum, z.betrag, z.art, z.bemerkung)


@router.post("/api/abrechnung/zahlungen/{zid}/storno")
def zahlung_stornieren(zid: int):
    _fach(zahlungen.zahlung_stornieren, zid)
    return {"ok": True}


class MahnOptionen(BaseModel):
    pauschale: bool = False
    zinsen: bool = False


@router.post("/api/abrechnung/rechnungen/{rid}/mahnung/vorschau")
def mahnung_vorschau(rid: int, o: MahnOptionen):
    return _fach(zahlungen.mahnung_vorschau, rid, pauschale=o.pauschale, zinsen=o.zinsen)


@router.post("/api/abrechnung/rechnungen/{rid}/mahnung")
def mahnung_erstellen(rid: int, o: MahnOptionen):
    return _fach(zahlungen.mahnung_erstellen, rid, pauschale=o.pauschale, zinsen=o.zinsen)


@router.get("/api/abrechnung/mahnungen/{mid}/druck", response_class=HTMLResponse)
def mahnung_druck(mid: int):
    m = _fach(zahlungen.mahnung_laden, mid)
    return HTMLResponse(druck.mahnung_html(m, rechnung.rechnung_laden(m["rechnung_id"])))


# ------------------------------------------------------------------ E-Mail-Versand

class Versand(BaseModel):
    empfaenger: str = ""


def _versenden(rid: int, art: str, empfaenger: str, betreff: str, html: str, anhaenge) -> dict:
    if not rechnung.EMAIL_RE.match(empfaenger):
        raise HTTPException(400, "Bitte eine gültige Empfänger-Adresse angeben.")
    try:
        mail_id = mail.senden(empfaenger, betreff, html, anhaenge,
                              antwort_an=rechnung.labor_laden().get("email", ""))
    except mail.VersandFehler as exc:
        with transaktion() as conn:
            conn.execute("INSERT INTO versand (rechnung_id, art, empfaenger, ergebnis) VALUES (?,?,?,?)",
                         (rid, art, empfaenger, f"Fehler: {exc}"[:500]))
        raise HTTPException(502, str(exc))
    with transaktion() as conn:
        conn.execute("INSERT INTO versand (rechnung_id, art, empfaenger, ergebnis) VALUES (?,?,?,?)",
                     (rid, art, empfaenger, f"gesendet ({mail_id})"))
        protokollieren(conn, f"{art}_versendet", f"rechnung:{rid}", empfaenger)
    return {"ok": True, "id": mail_id, "empfaenger": empfaenger}


def _anschreiben(r: dict, text: str) -> str:
    from html import escape
    lab = r["labor"]
    return (f"<p>Sehr geehrte Damen und Herren,</p><p>{text}</p>"
            f"<p>Mit freundlichen Grüßen<br>{escape(lab.get('inhaber', ''))}<br>{escape(lab.get('name', ''))}<br>"
            f"Tel. {escape(lab.get('telefon', ''))}</p>")


@router.post("/api/abrechnung/rechnungen/{rid}/senden")
def rechnung_senden(rid: int, v: Versand):
    r = _festgeschrieben(rid)
    empfaenger = (v.empfaenger or (r["praxis"] or {}).get("email", "")).strip()
    art = "Stornorechnung" if r["typ"] == "384" else "Rechnung"
    # Patientendaten stehen nur in den Anhängen, nicht im Mailtext.
    text = (f"anbei erhalten Sie unsere {art} {r['nummer']} vom {r['rechnungsdatum']} über "
            f"{r['brutto'].replace('.', ',')} € als E-Rechnung (XRechnung, XML) sowie als Ansichtsdokument (HTML).")
    anhaenge = [(f"XRechnung_{r['nummer']}.xml", xrechnung.erzeuge(r)),
                (f"{art}_{r['nummer']}.html", druck.dokument(r).encode("utf-8"))]
    return _versenden(rid, "rechnung", empfaenger, f"{art} {r['nummer']} – {r['labor']['name']}",
                      _anschreiben(r, text), anhaenge)


@router.post("/api/abrechnung/mahnungen/{mid}/senden")
def mahnung_senden(mid: int, v: Versand):
    m = _fach(zahlungen.mahnung_laden, mid)
    r = rechnung.rechnung_laden(m["rechnung_id"])
    empfaenger = (v.empfaenger or (r["praxis"] or {}).get("email", "")).strip()
    text = (f"anbei erhalten Sie unsere {m['bezeichnung']} zu Rechnung {r['nummer']}. "
            f"Offener Gesamtbetrag: {m['gesamt'].replace('.', ',')} €, zahlbar bis {m['frist']}.")
    anhaenge = [(f"{m['bezeichnung'].replace(' ', '_')}_{r['nummer']}.html",
                 druck.mahnung_html(m, r).encode("utf-8"))]
    return _versenden(r["id"], "mahnung", empfaenger, f"{m['bezeichnung']} zu Rechnung {r['nummer']}",
                      _anschreiben(r, text), anhaenge)


# ------------------------------------------------------------------ Auslieferung (Handy-App)

@router.get("/ausliefern", response_class=HTMLResponse)
def ausliefern_app():
    return HTMLResponse((Path(__file__).parent / "ausliefern.html").read_text(encoding="utf-8"))


@router.get("/ausliefern/manifest.json")
def ausliefern_manifest():
    return {
        "name": "To Smile Auslieferung", "short_name": "Auslieferung", "start_url": "/ausliefern",
        "scope": "/ausliefern", "display": "standalone", "background_color": "#f3f6f8", "theme_color": "#123a63",
        "lang": "de", "icons": [{"src": "/ausliefern/icon.svg", "sizes": "any", "type": "image/svg+xml",
                                 "purpose": "any maskable"}],
    }


ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" rx="96" '
        'fill="#123a63"/><path d="M96 200h208v152H96zM304 248h64l48 56v48h-112z" fill="#fff"/>'
        '<circle cx="160" cy="364" r="30" fill="#23a6b8"/><circle cx="360" cy="364" r="30" fill="#23a6b8"/>'
        '<text x="256" y="150" font-family="Arial" font-size="78" font-weight="700" fill="#fff" '
        'text-anchor="middle">TO SMILE</text></svg>')


@router.get("/ausliefern/icon.svg")
def ausliefern_icon():
    return Response(ICON, media_type="image/svg+xml")


@router.get("/api/abrechnung/auslieferung/auswahl")
def auslieferung_auswahl(q: str = ""):
    return auslieferung.auswahl(q)


class Liefernachweis(BaseModel):
    foto: str
    empfaenger: str = ""
    bemerkung: str = ""


@router.post("/api/abrechnung/rechnungen/{rid}/auslieferungen")
def auslieferung_erfassen(rid: int, l: Liefernachweis, cred: Optional[HTTPBasicCredentials] = Depends(_basic)):
    return _fach(auslieferung.erfassen, rid, l.foto, l.empfaenger, l.bemerkung, cred.username if cred else "")


@router.get("/api/abrechnung/rechnungen/{rid}/auslieferungen")
def auslieferungen(rid: int):
    return auslieferung.der_rechnung(rid)


@router.get("/api/abrechnung/auslieferungen/{aid}/foto")
def auslieferung_foto(aid: int):
    daten, mime = _fach(auslieferung.foto, aid)
    return Response(daten, media_type=mime, headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ Kostenvoranschlag

@router.get("/api/abrechnung/kv")
def kv_liste():
    return kv.liste()


class Freigabe(BaseModel):
    durch: str
    datum: str = ""


@router.post("/api/abrechnung/kv/{kid}/freigabe")
def kv_freigeben(kid: int, f: Freigabe):
    return _fach(kv.freigeben, kid, f.durch, f.datum)


@router.post("/api/abrechnung/kv/{kid}/ablehnung")
def kv_ablehnen(kid: int, daten: dict = Body(...)):
    _fach(kv.ablehnen, kid, str(daten.get("grund", "")))
    return {"ok": True}


@router.get("/api/abrechnung/kv/{kid}/druck", response_class=HTMLResponse)
def kv_druck(kid: int):
    r = _fach(rechnung.rechnung_laden, kid)
    if r.get("dokument") != "kv":
        raise HTTPException(404, "Kein Kostenvoranschlag.")
    return HTMLResponse(druck.kv_dokument(r))


@router.post("/api/abrechnung/kv/{kid}/senden")
def kv_senden(kid: int, v: Versand):
    r = _fach(rechnung.rechnung_laden, kid)
    if r.get("dokument") != "kv":
        raise HTTPException(404, "Kein Kostenvoranschlag.")
    if not r["positionen"]:
        raise HTTPException(400, "Der Kostenvoranschlag hat keine Positionen.")
    empfaenger = (v.empfaenger or (r["praxis"] or {}).get("email", "")).strip()
    text = (f"anbei erhalten Sie unseren Kostenvoranschlag {r['kv_nummer']} über {r['brutto'].replace('.', ',')} € "
            + (f"(geplanter Liefertermin: {r['liefertermin']}) " if r.get("liefertermin") else "")
            + "zur Prüfung. Bitte geben Sie ihn per Antwort auf diese E-Mail frei.")
    erg = _versenden(kid, "kv", empfaenger, f"Kostenvoranschlag {r['kv_nummer']} – {r['labor']['name']}",
                     _anschreiben(r, text), [(f"Kostenvoranschlag_{r['kv_nummer']}.html",
                                              druck.kv_dokument(r).encode("utf-8"))])
    with transaktion() as conn:
        kv.als_versendet_markieren(conn, kid)
    return erg


@router.get("/api/abrechnung/kontrolle")
def kontrolle():
    return kv.zur_kontrolle()


@router.post("/api/abrechnung/rechnungen/{rid}/festschreiben-und-senden")
def festschreiben_und_senden(rid: int, v: Versand):
    r = _fach(rechnung.festschreiben, rid)
    try:
        versand = rechnung_senden(rid, v)
    except HTTPException as exc:
        return {"rechnung": r, "versand": None, "versand_fehler": exc.detail}
    return {"rechnung": rechnung.rechnung_laden(rid), "versand": versand, "versand_fehler": None}


# ------------------------------------------------------------------ Dateien (3Shape-Export)

from fastapi import Request  # noqa: E402


@router.post("/api/abrechnung/rechnungen/{rid}/dateien")
async def datei_hochladen(rid: int, request: Request, name: str):
    inhalt = await request.body()
    return _fach(kv.datei_hochladen, rid, name, inhalt)


@router.get("/api/abrechnung/rechnungen/{rid}/dateien")
def datei_liste(rid: int):
    return kv.dateien(rid)


@router.get("/api/abrechnung/dateien/{did}")
def datei_herunterladen(did: int):
    d, inhalt = _fach(kv.datei_lesen, did)
    from urllib.parse import quote
    return Response(inhalt, media_type=d["mime"], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(d['name'])}"})


# ------------------------------------------------------------------ 3Shape-Eingangsordner

@router.post("/api/abrechnung/eingang/pruefen")
def eingang_pruefen():
    from . import eingang
    return eingang.pruefen()


@router.get("/api/abrechnung/eingang")
def eingang_status():
    from . import eingang
    ordner = eingang.eingang_ordner()
    wartend = [p.name for p in ordner.iterdir() if p.name not in ("verarbeitet", "fehler")]
    return {"ordner": str(ordner), "wartend": wartend,
            "automatisch": os.getenv("ABRECHNUNG_EINGANG_AKTIV", "").lower() in ("1", "ja", "true")}
