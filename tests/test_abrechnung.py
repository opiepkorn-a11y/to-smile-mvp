import datetime as dt
import os
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from abrechnung import db, rechnung, xrechnung

LABOR = {
    "name": "To Smile Dentallabor GmbH", "inhaber": "Max Muster", "strasse": "Laborweg 1",
    "plz": "80331", "ort": "München", "land": "DE", "telefon": "089 123456",
    "email": "rechnung@to-smile.example", "steuernummer": "143/123/45678", "ustid": "DE123456789",
    "iban": "DE89 3704 0044 0532 0130 00", "bic": "COBADEFFXXX", "bank": "Testbank",
    "zahlungsziel_tage": 30, "herstellungsort": "München", "herstellungsland": "DE",
    "prrc": "Max Muster, ZTM", "handelsregister": "HRB 1, AG München",
}
PRAXIS = {"name": "Zahnarztpraxis Dr. Beispiel", "zahnarzt": "Dr. Erika Beispiel", "strasse": "Hauptstr. 5",
          "plz": "80333", "ort": "München", "email": "praxis@beispiel.example", "kundennummer": "K-100"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ABRECHNUNG_DB", str(tmp_path / "t.db"))
    db.zuruecksetzen_fuer_tests()
    from main import app
    c = TestClient(app)
    yield c
    db.zuruecksetzen_fuer_tests()


def _setup(c):
    assert c.put("/api/abrechnung/labor", json=LABOR).status_code == 200
    pid = c.post("/api/abrechnung/praxen", json=PRAXIS).json()["id"]
    return pid


def _entwurf(c, pid, **extra):
    daten = {
        "praxis_id": pid, "abrechnungsart": "GKV", "patient": "Mustermann, Hans",
        "auftragsnummer": "A-77", "versorgung": "Brücke 14–16", "zahnangabe": "14-16",
        "leistungsdatum": "2026-12-01",
        "materialien": [{"bezeichnung": "NEM-Legierung", "hersteller": "X GmbH", "charge": "L123", "ce": "CE 0123"}],
        "positionen": [
            {"art": "BEL", "nummer": "001 0", "bezeichnung": "Modell", "menge": "2", "einzelpreis": "8.37", "mwst": "7"},
            {"art": "BEL", "nummer": "012 0", "bezeichnung": "Mittelwertartikulator", "menge": "1", "einzelpreis": "10.99", "mwst": "7"},
            {"art": "MAT", "nummer": "M-EM", "bezeichnung": "Legierung", "menge": "3.5", "einheit": "g", "einzelpreis": "1.333", "mwst": "7"},
            {"art": "SONST", "nummer": "", "bezeichnung": "Fotodokumentation", "menge": "1", "einzelpreis": "15", "mwst": "19"},
        ],
    }
    daten.update(extra)
    r = c.post("/api/abrechnung/rechnungen", json=daten)
    assert r.status_code == 200, r.text
    return r.json()


def test_berechnung_rundung():
    s = rechnung.berechne([
        {"menge": "3", "einzelpreis": "0.335", "mwst": "7"},
        {"menge": "1", "einzelpreis": "10", "mwst": "19"},
    ])
    assert s["zeilen"] == [Decimal("1.01"), Decimal("10.00")]
    assert s["netto"] == Decimal("11.01")
    assert s["mwst"] == Decimal("0.07") + Decimal("1.90")
    assert s["brutto"] == Decimal("12.98")


def test_iban():
    assert rechnung.iban_gueltig("DE89 3704 0044 0532 0130 00")
    assert not rechnung.iban_gueltig("DE89 3704 0044 0532 0130 01")


def test_pflichtangaben_blockieren(client):
    r = client.post("/api/abrechnung/rechnungen", json={"positionen": []}).json()
    assert any("Steuernummer" in f for f in r["fehler"])
    assert any("Praxis" in f for f in r["fehler"])
    res = client.post(f"/api/abrechnung/rechnungen/{r['id']}/festschreiben")
    assert res.status_code == 400
    assert "Pflichtangaben" in res.json()["detail"]


def test_ablauf_festschreiben_storno(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    assert e["fehler"] == []
    f = client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben").json()
    jahr = dt.date.today().year
    assert f["nummer"] == f"RE-{jahr}-00001"
    assert f["status"] == "festgeschrieben"
    # Einzelpreis 1.333 wird auf 1.33 gerundet: 3,5 x 1,33 = 4,655 -> 4,66
    # 16,74 + 10,99 + 4,66 = 32,39 (7 %) -> 2,27 ; 15,00 (19 %) -> 2,85
    assert f["netto"] == "47.39" and f["mwst"] == "5.12" and f["brutto"] == "52.51"

    # Änderung und Löschung sind gesperrt
    assert client.put(f"/api/abrechnung/rechnungen/{e['id']}", json={"positionen": []}).status_code == 400
    assert client.delete(f"/api/abrechnung/rechnungen/{e['id']}").status_code == 400

    # Stammdatenänderung verändert die festgeschriebene Rechnung nicht
    client.put("/api/abrechnung/labor", json={"name": "Neuer Name"})
    assert client.get(f"/api/abrechnung/rechnungen/{e['id']}").json()["labor"]["name"] == LABOR["name"]
    client.put("/api/abrechnung/labor", json={"name": LABOR["name"]})

    s = client.post(f"/api/abrechnung/rechnungen/{e['id']}/storno", json={"grund": "Falsche Praxis"}).json()
    assert s["nummer"] == f"RE-{jahr}-00002" and s["typ"] == "384"
    assert s["brutto"] == "-52.51"
    assert client.get(f"/api/abrechnung/rechnungen/{e['id']}").json()["status"] == "storniert"
    assert client.post(f"/api/abrechnung/rechnungen/{e['id']}/storno", json={"grund": "x"}).status_code == 400
    assert client.get("/api/abrechnung/status").json()["kette"] == {"ok": True, "geprueft": 2}

    # Druck, Labor-XML, CSV
    html = client.get(f"/api/abrechnung/rechnungen/{e['id']}/druck").text
    assert "Herstellungsort" in html and "Anhang XIII" in html and "§ 12 Abs. 2 Nr. 6 UStG" in html
    lx = client.get(f"/api/abrechnung/rechnungen/{e['id']}/labor.xml")
    assert lx.status_code == 200
    ET.fromstring(lx.content)
    csv = client.get("/api/abrechnung/export/rechnungen.csv").text
    assert f"RE-{jahr}-00001" in csv and f"RE-{jahr}-00002" in csv


def test_datenbank_trigger_sperren_manipulation(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    conn = db.verbindung()
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE rechnungen SET brutto = '1.00' WHERE id = ?", (e["id"],))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE positionen SET einzelpreis = '0.01' WHERE rechnung_id = ?", (e["id"],))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM rechnungen WHERE id = ?", (e["id"],))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM protokoll")


def test_hashkette_erkennt_manipulation(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    conn = db.verbindung()
    conn.execute("DROP TRIGGER rechnung_unveraenderlich")
    conn.execute("UPDATE rechnungen SET patient = 'Anders' WHERE id = ?", (e["id"],))
    assert rechnung.kette_pruefen()["ok"] is False


def test_xml_erst_nach_festschreiben(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    assert client.get(f"/api/abrechnung/rechnungen/{e['id']}/xrechnung.xml").status_code == 400


def test_csv_import(client):
    r = client.post("/api/abrechnung/leistungen/import", content="art;nummer;bezeichnung;einheit;preis;mwst\n"
                    "BEL;001 0;Modell;Stück;8,37;7\nBEB;9999;Test;Stück;12.50;7\n",
                    headers={"Content-Type": "text/plain"})
    assert r.json() == {"importiert": 2}
    l = {x["nummer"]: x for x in client.get("/api/abrechnung/leistungen").json()}
    assert l["001 0"]["preis"] == "8.37"
    bad = client.post("/api/abrechnung/leistungen/import", content="art;nummer;bezeichnung;preis\nXX;1;a;1\n",
                      headers={"Content-Type": "text/plain"})
    assert bad.status_code == 400


# ---------------------------------------------------------------- KoSIT-Validierung

KOSIT = os.getenv("KOSIT_DIR")


def _xrechnungen(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    s = client.post(f"/api/abrechnung/rechnungen/{e['id']}/storno", json={"grund": "Test"}).json()
    return [client.get(f"/api/abrechnung/rechnungen/{i}/xrechnung.xml").content for i in (e["id"], s["id"])]


def test_xrechnung_struktur(client):
    for xml in _xrechnungen(client):
        root = ET.fromstring(xml)
        ns = {"cbc": xrechnung.NS["cbc"], "cac": xrechnung.NS["cac"]}
        assert root.find("cbc:CustomizationID", ns).text == xrechnung.CUSTOMIZATION
        assert root.find("cac:AccountingSupplierParty/cac:Party/cbc:EndpointID", ns).get("schemeID") == "EM"


@pytest.mark.skipif(not KOSIT, reason="KOSIT_DIR nicht gesetzt (Validator + XRechnung-Konfiguration)")
def test_xrechnung_kosit_validator(client, tmp_path):
    kosit = Path(KOSIT)
    jar = next((kosit / "val").glob("validationtool-*-standalone.jar"))
    dateien = []
    for i, xml in enumerate(_xrechnungen(client)):
        p = tmp_path / f"rechnung{i}.xml"
        p.write_bytes(xml)
        dateien.append(str(p))
    out = tmp_path / "berichte"
    out.mkdir()
    res = subprocess.run(["java", "-jar", str(jar), "-s", str(kosit / "conf" / "scenarios.xml"),
                          "-r", str(kosit / "conf"), "-o", str(out), "-h", *dateien],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr


def test_passwortschutz(client, monkeypatch):
    monkeypatch.setenv("ABRECHNUNG_PASSWORT", "geheim")
    assert client.get("/api/abrechnung/rechnungen").status_code == 401
    assert client.get("/abrechnung").status_code == 401
    assert client.get("/api/abrechnung/rechnungen", auth=("labor", "falsch")).status_code == 401
    assert client.get("/api/abrechnung/rechnungen", auth=("labor", "geheim")).status_code == 200
