"""Labor-XML für die Übergabe der Laborabrechnungsdaten an die Zahnarztpraxis.

HINWEIS ZUR RECHTSVERBINDLICHKEIT
Für Kassenleistungen nach BEL II schreibt Anlage 3 zum BEL II den
elektronischen Austausch der Laborabrechnungsdaten im XML-Format vor
(Übertragung über KIM in der Telematikinfrastruktur). Das verbindliche
XSD-Schema wird vom VDZI (vdzi.de, „Richtlinien und Verträge“) bzw. über
gkv-datenaustausch.de herausgegeben und ist hier NICHT nachgebaut, weil es
nicht frei abrufbar war.

Diese Datei erzeugt eine vollständige, strukturierte Abbildung aller
abrechnungsrelevanten Daten in einem eigenen Namensraum. Sobald das
offizielle XSD vorliegt, wird nur die Funktion `erzeuge` darauf angepasst
(alle Quelldaten sind bereits vorhanden) und mit `pruefe_gegen_xsd` geprüft.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .rechnung import berechne

NAMESPACE = "urn:to-smile:laborabrechnung:1.0"
N = "{%s}" % NAMESPACE


def _el(parent, tag, text=None, **attrib):
    e = ET.SubElement(parent, N + tag, {k: str(v) for k, v in attrib.items()})
    if text not in (None, ""):
        e.text = str(text)
    return e


def erzeuge(r: dict) -> bytes:
    if r["status"] == "entwurf":
        raise ValueError("Labor-XML nur für festgeschriebene Rechnungen.")
    ET.register_namespace("", NAMESPACE)
    summen = berechne(r["positionen"])
    labor, praxis = r["labor"], r["praxis"]

    root = ET.Element(N + "Laborrechnung", {"version": "1.0"})
    kopf = _el(root, "Kopf")
    _el(kopf, "Rechnungsnummer", r["nummer"])
    _el(kopf, "Rechnungsart", "Storno" if r["typ"] == "384" else "Rechnung")
    if r.get("storno_von_nummer"):
        _el(kopf, "BezugRechnungsnummer", r["storno_von_nummer"])
    _el(kopf, "Rechnungsdatum", r["rechnungsdatum"])
    _el(kopf, "Leistungsdatum", r["leistungsdatum"])
    _el(kopf, "Abrechnungsart", r["abrechnungsart"])
    _el(kopf, "Auftragsnummer", r.get("auftragsnummer"))
    _el(kopf, "Pruefsumme", r["hash"], verfahren="SHA-256")

    lab = _el(root, "Labor")
    for k in ("name", "inhaber", "strasse", "plz", "ort", "land", "telefon", "email",
              "steuernummer", "ustid"):
        _el(lab, k.capitalize(), labor.get(k))

    pr = _el(root, "Praxis")
    for k in ("name", "zahnarzt", "strasse", "plz", "ort", "land", "email", "kundennummer"):
        _el(pr, k.capitalize(), praxis.get(k))

    fall = _el(root, "Behandlungsfall")
    _el(fall, "Patient", r.get("patient"))
    _el(fall, "Versorgung", r.get("versorgung"))
    _el(fall, "Zahnangabe", r.get("zahnangabe"))
    h = _el(fall, "Herstellung")
    _el(h, "Ort", r["herstellungsort"])
    _el(h, "Land", r["herstellungsland"])

    mats = _el(root, "Materialien")
    for m in r.get("materialien_liste", []):
        me = _el(mats, "Material")
        for k in ("bezeichnung", "hersteller", "charge", "ce", "menge"):
            _el(me, k.capitalize(), m.get(k))

    pos = _el(root, "Positionen")
    for p, betrag in zip(r["positionen"], summen["zeilen"]):
        pe = _el(pos, "Position", nr=p["pos"])
        _el(pe, "Verzeichnis", {"BEL": "BEL II", "BEB": "BEB"}.get(p["art"], p["art"]))
        _el(pe, "Leistungsnummer", p["nummer"])
        _el(pe, "Bezeichnung", p["bezeichnung"])
        _el(pe, "Zahn", p.get("zahn"))
        _el(pe, "Menge", p["menge"], einheit=p["einheit"])
        _el(pe, "Einzelpreis", p["einzelpreis"], waehrung="EUR")
        _el(pe, "Steuersatz", p["mwst"])
        _el(pe, "Betrag", f"{betrag:.2f}", waehrung="EUR")

    s = _el(root, "Summen")
    for st in summen["steuern"]:
        _el(s, "Steuer", f"{st['steuer']:.2f}", satz=st["satz"], basis=f"{st['basis']:.2f}")
    _el(s, "Netto", f"{summen['netto']:.2f}")
    _el(s, "Umsatzsteuer", f"{summen['mwst']:.2f}")
    _el(s, "Brutto", f"{summen['brutto']:.2f}")

    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


def pruefe_gegen_xsd(xml: bytes, xsd_pfad: str) -> list[str]:
    """Prüft XML gegen ein XSD (z. B. das offizielle VDZI-Schema). Benötigt lxml."""
    from lxml import etree

    schema = etree.XMLSchema(etree.parse(xsd_pfad))
    doc = etree.fromstring(xml)
    if schema.validate(doc):
        return []
    return [f"Zeile {e.line}: {e.message}" for e in schema.error_log]
