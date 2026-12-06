import datetime as dt
import sqlite3

from abrechnung import backup, db
from tests.test_abrechnung import _entwurf, _setup, client  # noqa: F401


def test_sicherung_und_wiederherstellung(client, tmp_path):
    pid = _setup(client)
    e = _entwurf(client, pid)
    client.post(f"/api/abrechnung/rechnungen/{e['id']}/festschreiben")
    datei = backup.sichern(tmp_path / "backup")
    kopie = sqlite3.connect(datei)
    assert kopie.execute("SELECT nummer FROM rechnungen").fetchone()[0].startswith("RE-")
    assert kopie.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # Unveränderbarkeit bleibt in der Sicherung erhalten
    assert kopie.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0] >= 5


def test_aufraeumen_behaelt_mindestens(tmp_path):
    ziel = tmp_path / "b"
    ziel.mkdir()
    heute = dt.date(2026, 12, 6)
    for i in range(30):
        tag = heute - dt.timedelta(days=i * 30)
        (ziel / f"abrechnung-{tag:%Y-%m-%d}_023000.db").write_bytes(b"x")
    weg = backup.aufraeumen(ziel, behalten_tage=400, mindestens=14, heute=heute)
    rest = sorted(ziel.glob("*.db"))
    assert len(rest) == 30 - len(weg)
    assert all((heute - dt.date.fromisoformat(p.stem[11:21])).days <= 400 for p in rest[-14:])
    assert len(rest) >= 14
    assert len(weg) == 16  # älter als 400 Tage: i >= 14


def test_naechster_lauf():
    jetzt = dt.datetime(2026, 12, 6, 3, 0)
    assert backup._naechster_lauf(dt.time(2, 30), jetzt) == dt.datetime(2026, 12, 7, 2, 30)
    assert backup._naechster_lauf(dt.time(4, 0), jetzt) == dt.datetime(2026, 12, 6, 4, 0)
