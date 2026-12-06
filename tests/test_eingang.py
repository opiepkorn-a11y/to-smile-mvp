import os
import time

from abrechnung import eingang
from tests.test_abrechnung import client  # noqa: F401


def _alt(pfad, sekunden=120):
    t = time.time() - sekunden
    for p in [pfad, *pfad.rglob("*")] if pfad.is_dir() else [pfad]:
        os.utime(p, (t, t))


def test_eingang_legt_kv_an(client, tmp_path, monkeypatch):
    ein = tmp_path / "eingang"
    monkeypatch.setenv("ABRECHNUNG_EINGANG", str(ein))
    ein.mkdir()
    (ein / "3S-100.zip").write_bytes(b"PK\x03\x04zip")
    fall = ein / "3S-200"
    fall.mkdir()
    (fall / "ok.stl").write_bytes(b"solid a")
    (fall / "auftrag.pdf").write_bytes(b"%PDF-1.4")
    (fall / "notiz.exe").write_bytes(b"x")  # wird ignoriert
    (ein / "laeuft.zip.crdownload").write_bytes(b"halb")
    frisch = ein / "3S-300.zip"
    frisch.write_bytes(b"PK neu")  # gerade erst heruntergeladen
    _alt(ein / "3S-100.zip"); _alt(fall)

    e = client.post("/api/abrechnung/eingang/pruefen").json()
    assert sorted(x["fall"] for x in e["neue_kv"]) == ["3S-100", "3S-200"]
    assert e["fehler"] == []
    kvs = {k["threeshape_fall"]: k for k in client.get("/api/abrechnung/kv").json()}
    assert set(kvs) == {"3S-100", "3S-200"}
    namen = [d["name"] for d in client.get(f"/api/abrechnung/rechnungen/{kvs['3S-200']['id']}/dateien").json()]
    assert sorted(namen) == ["auftrag.pdf", "ok.stl"]
    assert (ein / "verarbeitet").exists() and not (ein / "3S-100.zip").exists()
    assert frisch.exists() and (ein / "laeuft.zip.crdownload").exists()

    # Nachlieferung zum selben Fall ergänzt den offenen KV
    (ein / "3S-100.pdf").write_bytes(b"%PDF nachtrag")
    _alt(ein / "3S-100.pdf"); _alt(frisch)
    e2 = eingang.pruefen()
    assert [x["fall"] for x in e2["ergaenzt"]] == ["3S-100"]
    assert [x["fall"] for x in e2["neue_kv"]] == ["3S-300"]
    assert len(client.get("/api/abrechnung/kv").json()) == 3


def test_leerer_fallordner_landet_in_fehler(client, tmp_path, monkeypatch):
    ein = tmp_path / "e2"
    monkeypatch.setenv("ABRECHNUNG_EINGANG", str(ein))
    ein.mkdir()
    leer = ein / "3S-999"
    leer.mkdir()
    (leer / "x.exe").write_bytes(b"x")
    _alt(leer)
    e = eingang.pruefen()
    assert e["fehler"][0]["fall"] == "3S-999" and (ein / "fehler").exists()
