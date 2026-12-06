import base64
import hashlib
import sqlite3

import pytest

from abrechnung import auslieferung, backup, db
from tests.test_abrechnung import _entwurf, _setup, client  # noqa: F401

# kleinstes gültiges JPEG-Präfix genügt für die Typprüfung
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"
DATA_URL = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


def test_liefernachweis_erfassen_und_anzeigen(client):
    pid = _setup(client)
    e = _entwurf(client, pid)  # auch für Entwürfe möglich (Lieferung vor Rechnung)
    assert client.get("/ausliefern").status_code == 200
    assert client.get("/ausliefern/manifest.json").json()["start_url"] == "/ausliefern"

    wahl = client.get("/api/abrechnung/auslieferung/auswahl?q=muster").json()
    assert wahl[0]["id"] == e["id"] and wahl[0]["fotos"] == 0

    a = client.post(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen",
                    json={"foto": DATA_URL, "empfaenger": "Frau Meier", "bemerkung": "Empfang"}).json()
    assert a["sha256"] == hashlib.sha256(JPEG).hexdigest() and a["empfaenger"] == "Frau Meier"

    bild = client.get(f"/api/abrechnung/auslieferungen/{a['id']}/foto")
    assert bild.status_code == 200 and bild.content == JPEG and bild.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen").json()[0]["id"] == a["id"]
    assert client.get("/api/abrechnung/rechnungen").json()[0]["fotos"] == 1

    # Entwurf mit Liefernachweis ist nicht mehr löschbar
    assert client.delete(f"/api/abrechnung/rechnungen/{e['id']}").status_code == 400
    # Festschreiben bleibt möglich, Nachweis bleibt erhalten
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    assert len(client.get(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen").json()) == 1


def test_ungueltige_fotos(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    url = f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen"
    assert client.post(url, json={"foto": "kein-base64!!"}).status_code == 400
    assert client.post(url, json={"foto": base64.b64encode(b"GIF89a....").decode()}).status_code == 400
    assert client.post(url, json={"foto": ""}).status_code == 400


def test_unveraenderlich_und_manipulation_erkannt(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    a = client.post(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen", json={"foto": DATA_URL}).json()
    conn = db.verbindung()
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM auslieferungen")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE auslieferungen SET empfaenger = 'x'")
    (auslieferung.foto_ordner() / a["datei"]).write_bytes(JPEG + b"x")
    res = client.get(f"/api/abrechnung/auslieferungen/{a['id']}/foto")
    assert res.status_code == 400 and "verändert" in res.json()["detail"]


def test_kein_nachweis_fuer_storno(client):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/storno", json={"grund": "x"})
    res = client.post(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen", json={"foto": DATA_URL})
    assert res.status_code == 400
    assert client.get("/api/abrechnung/auslieferung/auswahl").json() == []


def test_fotos_im_backup(client, tmp_path):
    pid = _setup(client)
    e = _entwurf(client, pid)
    a = client.post(f"/api/abrechnung/rechnungen/{e['id']}/auslieferungen", json={"foto": DATA_URL}).json()
    ziel = tmp_path / "backup"
    assert backup.fotos_sichern(ziel) == 1
    assert (ziel / "fotos" / a["datei"]).read_bytes() == JPEG
    assert backup.fotos_sichern(ziel) == 0  # inkrementell
