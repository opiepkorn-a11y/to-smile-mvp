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

from . import druck, laborxml, rechnung, xrechnung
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
                "herstellungsland", "prrc", "rechnungspraefix"]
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
            "passwortschutz": bool(os.getenv("ABRECHNUNG_PASSWORT"))}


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
        "COALESCE(json_extract(NULLIF(r.praxis_snapshot,''), '$.name'), p.name) AS praxis "
        "FROM rechnungen r LEFT JOIN praxen p ON p.id = r.praxis_id ORDER BY r.id DESC")]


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
