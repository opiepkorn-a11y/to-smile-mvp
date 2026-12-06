import datetime as dt
import sqlite3

import pytest

from abrechnung import db, mail, rechnung, zahlungen
from tests.test_abrechnung import _entwurf, _setup, client  # noqa: F401  (Fixture)

HEUTE = dt.date.today()


def _ueberfaellige_rechnung(c, tage=60):
    pid = _setup(c)
    e = _entwurf(c, pid)
    rechnung.festschreiben(e["id"], heute=HEUTE - dt.timedelta(days=tage))
    return e["id"]


def test_zahlungen_und_offene_posten(client):
    rid = _ueberfaellige_rechnung(client)
    op = client.get("/api/abrechnung/offene-posten").json()
    assert op[0]["zustand"] == "ueberfaellig" and op[0]["offen"] == "52.51"

    assert client.post(f"/api/abrechnung/rechnungen/{rid}/zahlungen",
                       json={"datum": HEUTE.isoformat(), "betrag": "60"}).status_code == 400  # Überzahlung
    assert client.post(f"/api/abrechnung/rechnungen/{rid}/zahlungen",
                       json={"datum": (HEUTE + dt.timedelta(days=1)).isoformat(), "betrag": "1"}).status_code == 400
    r = client.post(f"/api/abrechnung/rechnungen/{rid}/zahlungen",
                    json={"datum": HEUTE.isoformat(), "betrag": "20,51"}).json()
    assert r["offen"] == "32.00" and r["bezahlt"] == "20.51"

    konto = client.get(f"/api/abrechnung/rechnungen/{rid}/konto").json()
    zid = konto["zahlungen"][0]["id"]
    assert client.post(f"/api/abrechnung/zahlungen/{zid}/storno").status_code == 200
    assert client.get(f"/api/abrechnung/rechnungen/{rid}/konto").json()["posten"]["offen"] == "52.51"

    client.post(f"/api/abrechnung/rechnungen/{rid}/zahlungen", json={"datum": HEUTE.isoformat(), "betrag": "52.51"})
    assert client.get("/api/abrechnung/offene-posten").json() == []
    assert client.get("/api/abrechnung/offene-posten?alle=true").json()[0]["zustand"] == "bezahlt"

    conn = db.verbindung()
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM zahlungen")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE zahlungen SET betrag = '1.00'")


def test_keine_mahnung_vor_faelligkeit(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    res = client.post(f"/api/abrechnung/rechnungen/{e['id']}/mahnung", json={})
    assert res.status_code == 400 and "überfällig" in res.json()["detail"]


def test_mahnstufen(client):
    rid = _ueberfaellige_rechnung(client, tage=90)
    client.put("/api/abrechnung/labor", json={"mahngebuehr": "5", "basiszinssatz": "1,27", "mahnfrist_tage": 10})

    m1 = client.post(f"/api/abrechnung/rechnungen/{rid}/mahnung", json={"pauschale": True, "zinsen": True}).json()
    assert m1["stufe"] == 1 and m1["gebuehr"] == "0.00" and m1["pauschale"] == "0.00" and m1["zinsen"] == "0.00"
    assert m1["gesamt"] == "52.51" and m1["hinweise"]
    # Frist läuft noch
    assert client.post(f"/api/abrechnung/rechnungen/{rid}/mahnung", json={}).status_code == 400

    # Zweite Stufe nach Fristablauf simulieren
    m2 = zahlungen.mahnung_erstellen(rid, heute=HEUTE + dt.timedelta(days=11), pauschale=True, zinsen=True)
    assert m2["stufe"] == 2 and m2["gebuehr"] == "5.00" and m2["pauschale"] == "40.00"
    # Verzug: frühestens Tag nach der 1. Mahnung bzw. 30 Tage nach Fälligkeit
    assert "10.27 % p. a." in m2["zinssatz"]
    assert rechnung.dez(m2["zinsen"]) > 0

    m3 = zahlungen.mahnung_erstellen(rid, heute=HEUTE + dt.timedelta(days=22), pauschale=True)
    assert m3["stufe"] == 3 and m3["pauschale"] == "0.00"  # Pauschale nur einmal
    assert m3["fruehere_kosten"] == "45.00"
    assert m3["gesamt"] == "102.51"  # 52,51 + 5 + 45
    with pytest.raises(rechnung.Fehler):
        zahlungen.mahnung_erstellen(rid, heute=HEUTE + dt.timedelta(days=40))

    html = client.get(f"/api/abrechnung/mahnungen/{m3['id']}/druck").text
    assert "2. und letzte Mahnung" in html and "102,51" in html


def test_storno_rechnung_nicht_in_offenen_posten(client):
    rid = _ueberfaellige_rechnung(client)
    client.post(f"/api/abrechnung/rechnungen/{rid}/storno", json={"grund": "Fehler"})
    assert client.get("/api/abrechnung/offene-posten").json() == []
    assert client.post(f"/api/abrechnung/rechnungen/{rid}/zahlungen",
                       json={"datum": HEUTE.isoformat(), "betrag": "1"}).status_code == 400


def test_rechnung_per_mail(client, monkeypatch):
    gesendet = []
    monkeypatch.setattr(mail, "senden", lambda *a, **kw: gesendet.append((a, kw)) or "mail-1")
    rid = _ueberfaellige_rechnung(client)
    r = client.post(f"/api/abrechnung/rechnungen/{rid}/senden", json={}).json()
    assert r["empfaenger"] == "praxis@beispiel.example"
    (empfaenger, betreff, html, anhaenge), kw = gesendet[0]
    namen = [n for n, _ in anhaenge]
    assert namen[0].startswith("XRechnung_") and namen[0].endswith(".xml")
    assert b"<Invoice" in anhaenge[0][1]
    assert "Mustermann" not in html  # keine Patientendaten im Mailtext
    assert kw["antwort_an"] == "rechnung@to-smile.example"

    m = client.post(f"/api/abrechnung/rechnungen/{rid}/mahnung", json={}).json()
    assert client.post(f"/api/abrechnung/mahnungen/{m['id']}/senden", json={}).status_code == 200
    versand = client.get(f"/api/abrechnung/rechnungen/{rid}/konto").json()["versand"]
    assert [v["art"] for v in versand] == ["mahnung", "rechnung"]


def test_mail_fehler_wird_protokolliert(client, monkeypatch):
    def kaputt(*a, **kw):
        raise mail.VersandFehler("Mailversand ist nicht eingerichtet")
    monkeypatch.setattr(mail, "senden", kaputt)
    rid = _ueberfaellige_rechnung(client)
    res = client.post(f"/api/abrechnung/rechnungen/{rid}/senden", json={})
    assert res.status_code == 502
    assert client.get(f"/api/abrechnung/rechnungen/{rid}/konto").json()["versand"][0]["ergebnis"].startswith("Fehler")


def test_migration_alter_datenbank(tmp_path, monkeypatch):
    pfad = tmp_path / "alt.db"
    alt = sqlite3.connect(pfad)
    alt.executescript("CREATE TABLE labor (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT NOT NULL DEFAULT '');"
                      "INSERT INTO labor (id) VALUES (1);")
    alt.close()
    monkeypatch.setenv("ABRECHNUNG_DB", str(pfad))
    db.zuruecksetzen_fuer_tests()
    spalten = {z[1] for z in db.verbindung().execute("PRAGMA table_info(labor)")}
    assert {"mahnfrist_tage", "mahngebuehr", "basiszinssatz"} <= spalten
    db.zuruecksetzen_fuer_tests()
