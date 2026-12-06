import base64
import datetime as dt

from abrechnung import mail
from tests.test_abrechnung import PRAXIS, _setup, client  # noqa: F401
from tests.test_auslieferung import DATA_URL

HEUTE = dt.date.today()


def _kv(c, pid):
    daten = {
        "dokument": "kv", "praxis_id": pid, "abrechnungsart": "PRIVAT", "patient": "Mustermann, Hans",
        "auftragsnummer": "TS-1", "versorgung": "Zirkonkrone 26", "zahnangabe": "26",
        "liefertermin": (HEUTE + dt.timedelta(days=5)).isoformat(), "threeshape_fall": "3S-12345",
        "positionen": [{"art": "BEB", "nummer": "P-ZRK", "bezeichnung": "Zirkonkrone", "menge": "1",
                        "einzelpreis": "189.00", "mwst": "7"}],
    }
    r = c.post("/api/abrechnung/rechnungen", json=daten)
    assert r.status_code == 200, r.text
    return r.json()


def test_kv_ablauf_bis_rechnung(client, monkeypatch):
    gesendet = []
    monkeypatch.setattr(mail, "senden", lambda *a, **kw: gesendet.append(a) or "m1")
    pid = _setup(client)
    k = _kv(client, pid)
    assert k["dokument"] == "kv" and k["kv_nummer"] == f"KV-{HEUTE.year}-0001" and k["kv_status"] == "offen"
    # KV taucht nicht in der Rechnungsliste auf und kann nicht festgeschrieben werden
    assert client.get("/api/abrechnung/rechnungen").json() == []
    assert client.post(f"/api/abrechnung/rechnungen/{k['id']}/festschreiben").status_code == 400
    assert "Kostenvoranschlag" in client.get(f"/api/abrechnung/kv/{k['id']}/druck").text

    # 3Shape-Datei
    up = client.post(f"/api/abrechnung/rechnungen/{k['id']}/dateien?name=scan_OK.stl", content=b"solid test")
    assert up.status_code == 200 and up.json()["name"] == "scan_OK.stl"
    assert client.post(f"/api/abrechnung/rechnungen/{k['id']}/dateien?name=boese.exe", content=b"x").status_code == 400

    # Versand an die Praxis
    assert client.post(f"/api/abrechnung/kv/{k['id']}/senden", json={}).status_code == 200
    assert gesendet[0][0] == PRAXIS["email"]
    assert client.get("/api/abrechnung/kv").json()[0]["kv_status"] == "versendet"

    # Freigabe -> Rechnungsentwurf
    assert client.post(f"/api/abrechnung/kv/{k['id']}/freigabe", json={"durch": ""}).status_code == 400
    f = client.post(f"/api/abrechnung/kv/{k['id']}/freigabe", json={"durch": "Dr. Beispiel per E-Mail"}).json()
    rid = f["rechnung_id"]
    r = client.get(f"/api/abrechnung/rechnungen/{rid}").json()
    assert r["dokument"] == "rechnung" and r["kv_id"] == k["id"] and r["brutto"] == "202.23"
    assert r["liefertermin"] == k["liefertermin"] and r["threeshape_fall"] == "3S-12345"
    assert len(client.get(f"/api/abrechnung/rechnungen/{rid}/dateien").json()) == 1
    # KV ist jetzt gesperrt und nicht löschbar
    assert client.put(f"/api/abrechnung/rechnungen/{k['id']}", json={"dokument": "kv"}).status_code == 400
    assert client.delete(f"/api/abrechnung/rechnungen/{k['id']}").status_code == 400
    assert client.post(f"/api/abrechnung/kv/{k['id']}/freigabe", json={"durch": "x"}).status_code == 400

    # Handy-App zeigt den Rechnungsentwurf (nicht den KV) mit Liefertermin
    wahl = client.get("/api/abrechnung/auslieferung/auswahl").json()
    assert [w["id"] for w in wahl] == [rid] and wahl[0]["liefertermin"] == k["liefertermin"]
    assert client.post(f"/api/abrechnung/rechnungen/{k['id']}/auslieferungen", json={"foto": DATA_URL}).status_code == 400

    # Auslieferung -> zur Kontrolle, Leistungsdatum = heute
    assert client.get("/api/abrechnung/kontrolle").json() == []
    client.post(f"/api/abrechnung/rechnungen/{rid}/auslieferungen", json={"foto": DATA_URL, "empfaenger": "Empfang"})
    kontrolle = client.get("/api/abrechnung/kontrolle").json()
    assert kontrolle[0]["id"] == rid and kontrolle[0]["leistungsdatum"] == HEUTE.isoformat()

    # Ein Klick: festschreiben und senden
    e = client.post(f"/api/abrechnung/rechnungen/{rid}/festschreiben-und-senden", json={}).json()
    assert e["rechnung"]["status"] == "festgeschrieben" and e["versand"]["ok"] and e["versand_fehler"] is None
    assert client.get("/api/abrechnung/kontrolle").json() == []
    assert any(name.startswith("XRechnung_") for name, _ in gesendet[-1][3])


def test_festschreiben_bleibt_bei_mailfehler(client, monkeypatch):
    def kaputt(*a, **kw):
        raise mail.VersandFehler("kein Schlüssel")
    monkeypatch.setattr(mail, "senden", kaputt)
    pid = _setup(client)
    k = _kv(client, pid)
    rid = client.post(f"/api/abrechnung/kv/{k['id']}/freigabe", json={"durch": "Telefon"}).json()["rechnung_id"]
    client.post(f"/api/abrechnung/rechnungen/{rid}/auslieferungen", json={"foto": DATA_URL})
    e = client.post(f"/api/abrechnung/rechnungen/{rid}/festschreiben-und-senden", json={}).json()
    assert e["rechnung"]["status"] == "festgeschrieben" and "kein Schlüssel" in e["versand_fehler"]


def test_kv_ablehnen(client):
    pid = _setup(client)
    k = _kv(client, pid)
    assert client.post(f"/api/abrechnung/kv/{k['id']}/ablehnung", json={"grund": "zu teuer"}).status_code == 200
    assert client.get("/api/abrechnung/kv").json()[0]["kv_status"] == "abgelehnt"
    assert client.post(f"/api/abrechnung/kv/{k['id']}/freigabe", json={"durch": "x"}).status_code == 400
